"""A fake Cloudflare (REST, GraphQL, Workers AI, R2 S3 endpoint) and fake GitHub releases, in memory.
Tests plug it into cfpanel.net.transport, so nothing ever reaches a real account."""
import hashlib
import json
import re
import urllib.parse
from xml.sax.saxutils import escape

from cfpanel.net import Response

ACCOUNT = "a" * 32
ZONE = "z" * 32
GOOD_TOKEN = "T" * 40


def ok(result, **extra):
    body = {"success": True, "errors": [], "messages": [], "result": result}
    body.update(extra)
    return Response(200, {"content-type": "application/json"}, json.dumps(body).encode())


def err(status, code, message):
    return Response(status, {}, json.dumps({"success": False, "errors": [{"code": code, "message": message}]}).encode())


class FakeCloudflare:
    def __init__(self):
        self.calls = []
        self.denied = set()          # feature path fragments that return 403
        self.dns = {}
        self.n = 0
        self.settings = {"ssl": "full", "always_use_https": "off", "development_mode": "off",
                         "security_level": "medium"}
        self.tunnels = {}
        self.tunnel_configs = {}
        self.rulesets = {}            # phase -> {"id":..., "rules":[...]}
        self.access_apps, self.idps, self.widgets = [], [], []
        self.buckets = [{"name": "site-backups", "creation_date": "2026-11-01T00:00:00Z"}]
        self.objects = {}             # (bucket, key) -> (bytes, meta)
        self.pages = [{"name": "my-site", "subdomain": "my-site.pages.dev"}]
        self.deployments = {"my-site": [{"id": "dep1", "created_on": "2026-11-30T10:00:00Z", "environment":
                                         "production", "url": "https://dep1.my-site.pages.dev",
                                         "latest_stage": {"status": "success"}}]}
        self.assets = set()
        self.uploaded = []
        self.manifests = []
        self.purged = []
        self.ai_calls = []
        self.ai_reply = "Sure."
        self.ai_usage = {"prompt_tokens": 500, "completion_tokens": 100}
        self.ai_neurons_today = 0.0
        self.release = None
        self.release_bytes = b""
        self.app_release_tag = "v1.0.0"

    # ------------------------------------------------------------ transport
    def __call__(self, method, url, headers, data, timeout, stream_to=None):
        u = urllib.parse.urlsplit(url)
        q = dict(urllib.parse.parse_qsl(u.query))
        if hasattr(data, "read"):
            data = data.read()
        self.calls.append((method, u.netloc, u.path, q))
        if u.netloc.endswith(".r2.cloudflarestorage.com"):
            return self._s3(method, u.path, q, headers, data or b"", stream_to)
        if u.netloc == "api.github.com":
            return self._github(u.path)
        if u.netloc == "github.com" and "/releases/download/" in u.path:
            if stream_to is not None:
                stream_to.write(self.release_bytes)
                return Response(200, {}, b"")
            return Response(200, {}, self.release_bytes)
        if u.netloc == "127.0.0.1:20241":
            return Response(200, {}, b"ok")
        assert u.netloc == "api.cloudflare.com", f"unexpected host {u.netloc}"
        path = u.path[len("/client/v4"):]
        auth = headers.get("Authorization", "")
        if path.startswith("/pages/assets/"):
            return self._assets(path, auth, data)
        if auth != f"Bearer {GOOD_TOKEN}":
            return err(401, 1000, "Invalid API Token")
        for frag in self.denied:
            if frag in path:
                return err(403, 10000, "Authentication error")
        body = json.loads(data) if data and isinstance(data, (bytes, bytearray)) and data[:1] in (b"{", b"[") else data
        return self._route(method, path, q, body, headers)

    # ------------------------------------------------------------ REST
    def _route(self, m, p, q, body, headers):
        A, Z = f"/accounts/{ACCOUNT}", f"/zones/{ZONE}"
        if p in ("/user/tokens/verify",):
            return ok({"id": "tok", "status": "active"})
        if p == "/accounts":
            return ok([{"id": ACCOUNT, "name": "Example Account"}], result_info={"total_pages": 1})
        if p == "/zones":
            return ok([{"id": ZONE, "name": "example.com", "plan": {"name": "Free Website"},
                        "account": {"id": ACCOUNT, "name": "Example Account"}}], result_info={"total_pages": 1})
        if p == f"{Z}/dns_records":
            if m == "GET":
                return ok(list(self.dns.values()), result_info={"total_pages": 1})
            self.n += 1
            rid = f"rec{self.n}"
            rec = dict(body, id=rid, proxiable=body["type"] in ("A", "AAAA", "CNAME"))
            self.dns[rid] = rec
            return ok(rec)
        mm = re.fullmatch(Z + r"/dns_records/(\w+)", p)
        if mm:
            rid = mm.group(1)
            if m == "DELETE":
                self.dns.pop(rid)
                return ok({"id": rid})
            self.dns[rid].update(body)
            return ok(self.dns[rid])
        mm = re.fullmatch(Z + r"/settings/(\w+)", p)
        if mm:
            if m == "PATCH":
                self.settings[mm.group(1)] = body["value"]
            return ok({"id": mm.group(1), "value": self.settings.get(mm.group(1))})
        if p == f"{Z}/purge_cache":
            self.purged.append(body)
            return ok({"id": ZONE})
        if p == f"{Z}/ssl/certificate_packs":
            return ok([{"type": "universal", "status": "active", "certificates": [{"expires_on": "2027-02-01T00:00:00Z"}]}])
        mm = re.fullmatch(Z + r"/rulesets/phases/(\w+)/entrypoint", p)
        if mm:
            ph = mm.group(1)
            if m == "GET":
                if ph not in self.rulesets:
                    return err(404, 10003, "not found")
                return ok(self.rulesets[ph])
            rules = [dict(r, id=f"r{i}") for i, r in enumerate(body["rules"])]
            self.rulesets[ph] = {"id": f"rs-{ph}", "rules": rules}
            return ok(self.rulesets[ph])
        mm = re.fullmatch(Z + r"/rulesets/rs-(\w+)/rules(?:/(\w+))?", p)
        if mm:
            rs = self.rulesets[mm.group(1)]
            if m == "POST":
                rs["rules"].append(dict(body, id=f"r{len(rs['rules']) + 10}"))
            elif m == "DELETE":
                rs["rules"] = [r for r in rs["rules"] if r["id"] != mm.group(2)]
            return ok(rs)
        if p == f"{Z}/rulesets":
            return ok(list(self.rulesets.values()))
        if p == f"{Z}/email/routing":
            return ok({"enabled": True, "status": "ready"})
        if p == f"{Z}/email/routing/rules":
            return ok([{"name": "Hello", "enabled": True, "matchers": [{"type": "literal", "value": "hi@example.com"}],
                        "actions": [{"type": "forward", "value": ["me@example.net"]}]}])
        if p == f"{A}/email/routing/addresses":
            return ok([{"email": "me@example.net", "verified": "2026-10-01"}])
        # tunnels
        if p == f"{A}/cfd_tunnel":
            if m == "GET":
                return ok(list(self.tunnels.values()), result_info={"total_pages": 1})
            tid = f"1111-{len(self.tunnels)}"
            self.tunnels[tid] = {"id": tid, "name": body["name"], "status": "inactive", "connections": []}
            return ok(self.tunnels[tid])
        mm = re.fullmatch(A + r"/cfd_tunnel/([\w-]+)(/token|/configurations|/connections)?", p)
        if mm:
            tid, sub = mm.group(1), mm.group(2)
            if sub == "/token":
                return ok("eyJhIjoiZmFrZSJ9" + "x" * 30)
            if sub == "/configurations":
                if m == "PUT":
                    self.tunnel_configs[tid] = body["config"]
                return ok({"config": self.tunnel_configs.get(tid, {})})
            if m == "DELETE":
                return ok(self.tunnels.pop(tid))
            return ok(self.tunnels[tid])
        # access / turnstile
        if p == f"{A}/access/identity_providers":
            if m == "POST":
                self.idps.append(dict(body, id="idp1"))
                return ok(self.idps[-1])
            return ok(self.idps)
        if p == f"{A}/access/apps":
            if m == "POST":
                self.access_apps.append(dict(body, id=f"app{len(self.access_apps)}"))
                return ok(self.access_apps[-1])
            return ok(self.access_apps)
        if p == f"{A}/challenges/widgets":
            if m == "POST":
                self.widgets.append(dict(body, sitekey="0x4AAAAfake", secret="0x4AAAsecret"))
                return ok(self.widgets[-1])
            return ok(self.widgets, result_info={"total_pages": 1})
        # R2 (bucket level)
        if p == f"{A}/r2/buckets":
            if m == "POST":
                self.buckets.append({"name": body["name"]})
                return ok(self.buckets[-1])
            return ok({"buckets": self.buckets})
        if re.fullmatch(A + r"/r2/buckets/[\w-]+/domains/custom", p):
            return ok({"domains": []})
        if re.fullmatch(A + r"/r2/buckets/[\w-]+/domains/managed", p):
            return ok({"enabled": False, "domain": "pub-x.r2.dev"})
        # Pages
        if p == f"{A}/pages/projects":
            if m == "POST":
                self.pages.append({"name": body["name"], "subdomain": f"{body['name']}.pages.dev"})
                return ok(self.pages[-1])
            return ok(self.pages)
        mm = re.fullmatch(A + r"/pages/projects/([\w-]+)/(upload-token|deployments)(?:/(\w+)/rollback)?", p)
        if mm:
            proj, what, dep = mm.groups()
            if what == "upload-token":
                return ok({"jwt": "PAGESJWT"})
            if dep:
                return ok({"id": dep, "rolled_back": True})
            if m == "POST":
                ctype = headers.get("Content-Type", "")
                assert ctype.startswith("multipart/form-data")
                txt = body.decode("utf-8", "replace")
                man = re.search(r'name="manifest"\r\n\r\n(.*?)\r\n--', txt, re.S).group(1)
                self.manifests.append(json.loads(man))
                d = {"id": f"dep{len(self.deployments[proj]) + 1}", "url": "https://new.my-site.pages.dev",
                     "environment": "production", "created_on": "2026-12-03T10:00:00Z",
                     "latest_stage": {"status": "success"}}
                self.deployments[proj].insert(0, d)
                return ok(d)
            return ok(self.deployments.get(proj, []))
        if p == f"{A}/workers/scripts":
            return ok([{"id": "hello-worker", "modified_on": "2026-11-20T00:00:00Z"}])
        # Workers AI
        if p == f"{A}/ai/models/search":
            return ok([{"name": "@cf/meta/llama-3.1-8b-instruct-fp8-fast"}])
        mm = re.fullmatch(A + r"/ai/run/(.+)", p)
        if mm:
            self.ai_calls.append({"model": mm.group(1), "body": body})
            return ok({"response": self.ai_reply, "usage": self.ai_usage})
        if p == "/graphql":
            return self._graphql(body)
        return err(404, 7003, f"fake: no route {m} {p}")

    def _graphql(self, body):
        qy = body["query"]
        if "httpRequests1dGroups" in qy:
            rows = [{"dimensions": {"date": f"2026-11-{d:02d}"},
                     "sum": {"requests": 1000 * d, "bytes": 5_000_000 * d, "cachedRequests": 600 * d,
                             "cachedBytes": 3_000_000 * d, "threats": d, "pageViews": 300 * d},
                     "uniq": {"uniques": 50 * d}} for d in range(1, 8)]
            return ok(None) if False else Response(200, {}, json.dumps(
                {"data": {"viewer": {"zones": [{"httpRequests1dGroups": rows}]}}, "errors": None}).encode())
        if "r2StorageAdaptiveGroups" in qy:
            data = {"viewer": {"accounts": [{
                "r2StorageAdaptiveGroups": [
                    {"max": {"payloadSize": 2_000_000_000, "metadataSize": 1000, "objectCount": 40},
                     "dimensions": {"bucketName": "site-backups", "datetime": "2026-12-03T00:00:00Z"}},
                    {"max": {"payloadSize": 1_000_000_000, "metadataSize": 1000, "objectCount": 30},
                     "dimensions": {"bucketName": "site-backups", "datetime": "2026-12-02T00:00:00Z"}}],
                "r2OperationsAdaptiveGroups": [
                    {"sum": {"requests": 1200}, "dimensions": {"actionType": "PutObject"}},
                    {"sum": {"requests": 300}, "dimensions": {"actionType": "ListObjects"}},
                    {"sum": {"requests": 5000}, "dimensions": {"actionType": "GetObject"}}]}]}}
            return Response(200, {}, json.dumps({"data": data}).encode())
        if "aiInferenceAdaptiveGroups" in qy:
            data = {"viewer": {"accounts": [{"aiInferenceAdaptiveGroups": [
                {"sum": {"totalNeurons": self.ai_neurons_today}}]}]}}
            return Response(200, {}, json.dumps({"data": data}).encode())
        return Response(200, {}, json.dumps({"data": {"viewer": {"accounts": [{"accountTag": ACCOUNT}]}}}).encode())

    def _assets(self, path, auth, data):
        assert auth == "Bearer PAGESJWT"
        body = json.loads(data)
        if path.endswith("check-missing"):
            return ok([h for h in body["hashes"] if h not in self.assets])
        if path.endswith("upload"):
            for item in body:
                self.assets.add(item["key"])
                self.uploaded.append(item["key"])
            return ok({"successful_key_count": len(body)})
        if path.endswith("upsert-hashes"):
            return ok(None)
        return err(404, 1, "no")

    def _github(self, path):
        if path == "/repos/cloudflare/cloudflared/releases/latest":
            return Response(200, {}, json.dumps(self.release).encode())
        if path.endswith("/releases/latest"):
            return Response(200, {}, json.dumps({"tag_name": self.app_release_tag}).encode())
        return Response(404, {}, b"{}")

    # ------------------------------------------------------------ S3
    def _s3(self, m, path, q, headers, data, stream_to):
        assert headers["Authorization"].startswith("AWS4-HMAC-SHA256 Credential=AKFAKE/")
        assert headers["x-amz-content-sha256"] == hashlib.sha256(data).hexdigest() or m != "PUT"
        parts = urllib.parse.unquote(path).lstrip("/").split("/", 1)
        bucket, key = parts[0], (parts[1] if len(parts) > 1 else "")
        if not bucket:
            xml = "".join(f"<Bucket><Name>{b['name']}</Name></Bucket>" for b in self.buckets)
            return Response(200, {}, f'<ListAllMyBucketsResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                                     f"<Buckets>{xml}</Buckets></ListAllMyBucketsResult>".encode())
        if m == "PUT":
            self.objects[(bucket, key)] = (data, {"modified": "2026-12-03T07:00:00.000Z"})
            return Response(200, {"ETag": '"x"'}, b"")
        if m == "DELETE":
            self.objects.pop((bucket, key), None)
            return Response(204, {}, b"")
        if m == "HEAD":
            if (bucket, key) not in self.objects:
                return Response(404, {}, b"")
            return Response(200, {"Content-Length": str(len(self.objects[(bucket, key)][0]))}, b"")
        if m == "GET" and key:
            if (bucket, key) not in self.objects:
                return Response(404, {}, b"<Error/>")
            b = self.objects[(bucket, key)][0]
            if stream_to is not None:
                stream_to.write(b)
                return Response(200, {}, b"")
            return Response(200, {}, b)
        prefix, delim = q.get("prefix", ""), q.get("delimiter", "")
        keys = sorted(k for (bk, k) in self.objects if bk == bucket and k.startswith(prefix))
        folders, objs = set(), []
        for k in keys:
            rest = k[len(prefix):]
            if delim and delim in rest:
                folders.add(prefix + rest.split(delim)[0] + delim)
            else:
                objs.append(k)
        xml = "".join(f"<Contents><Key>{escape(k)}</Key><Size>{len(self.objects[(bucket, k)][0])}</Size>"
                      f"<LastModified>{self.objects[(bucket, k)][1]['modified']}</LastModified><ETag>\"e\"</ETag>"
                      f"</Contents>" for k in objs)
        xml += "".join(f"<CommonPrefixes><Prefix>{escape(f)}</Prefix></CommonPrefixes>" for f in sorted(folders))
        return Response(200, {}, f'<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">'
                                 f"<IsTruncated>false</IsTruncated>{xml}</ListBucketResult>".encode())
