"""Cloudflare's public API (v4 REST + GraphQL Analytics), with the person's OWN token.

Only free-plan features are used. Nothing here turns on a paid plan or a paid add-on.
The app talks to api.cloudflare.com only (plus R2's S3 endpoint and cloudflared's official
GitHub releases in their own modules)."""
import json
import uuid
from datetime import date, datetime, timedelta, timezone

from . import net

API = "https://api.cloudflare.com/client/v4"

# Permissions I suggest for the token (Cloudflare dashboard > My Profile > API Tokens > Create Custom Token).
SUGGESTED_PERMISSIONS = [
    ("Account", "Cloudflare Tunnel", "Edit"),
    ("Account", "Workers R2 Storage", "Edit"),
    ("Account", "Cloudflare Pages", "Edit"),
    ("Account", "Workers AI", "Read"),
    ("Account", "Account Analytics", "Read"),
    ("Account", "Access: Apps and Policies", "Edit"),
    ("Account", "Access: Organizations, Identity Providers, and Groups", "Edit"),
    ("Account", "Turnstile", "Edit"),
    ("Account", "Workers Scripts", "Read"),
    ("Account", "Email Routing Addresses", "Read"),
    ("Zone", "Zone", "Read"),
    ("Zone", "DNS", "Edit"),
    ("Zone", "Zone Settings", "Edit"),
    ("Zone", "Cache Purge", "Purge"),
    ("Zone", "Zone WAF", "Edit"),
    ("Zone", "Analytics", "Read"),
    ("Zone", "Email Routing Rules", "Read"),
]


class CFError(Exception):
    def __init__(self, message, status=None, codes=None):
        super().__init__(message)
        self.status = status
        self.codes = codes or []


def _friendly(ex):
    body = getattr(ex, "body", None)
    codes, msgs = [], []
    if isinstance(body, dict):
        for e in body.get("errors") or []:
            codes.append(e.get("code"))
            msgs.append(f"{e.get('message')} (code {e.get('code')})")
    msg = "; ".join(msgs) or str(ex)
    if getattr(ex, "status", None) == 403:
        msg += ("\n\nYour token doesn't have permission for this. Add the permission to the token in "
                "the Cloudflare dashboard (My Profile > API Tokens) and try again.")
    if getattr(ex, "status", None) == 401:
        msg += "\n\nThe token was refused. It may be wrong, expired or rolled."
    return CFError(msg, getattr(ex, "status", None), codes)


class CF:
    def __init__(self, token, account_id=""):
        self.token = (token or "").strip()
        self.account_id = account_id or ""

    # ------------------------------------------------------------ plumbing
    def _h(self, extra=None):
        h = {"Authorization": f"Bearer {self.token}"}
        h.update(extra or {})
        return h

    def call(self, method, path, params=None, body=None, data=None, headers=None, full=False):
        if not self.token:
            raise CFError("Add your Cloudflare API token first (Setup).")
        url = path if path.startswith("http") else API + path
        try:
            r = net.request(method, url, params=params, json_body=body, data=data, headers=self._h(headers))
        except net.HttpError as ex:
            raise _friendly(ex)
        j = r.json() if r.body else {}
        if isinstance(j, dict) and j.get("success") is False:
            raise _friendly(net.HttpError(r.status, j))
        return j if full else (j.get("result") if isinstance(j, dict) else j)

    def paged(self, path, params=None, per_page=100, limit=5000):
        out, page = [], 1
        while True:
            p = dict(params or {})
            p.update(page=page, per_page=per_page)
            j = self.call("GET", path, params=p, full=True)
            res = j.get("result") or []
            out += res
            info = j.get("result_info") or {}
            total_pages = info.get("total_pages") or 1
            if page >= total_pages or not res or len(out) >= limit:
                return out
            page += 1

    def _acct(self):
        if not self.account_id:
            raise CFError("Pick your Cloudflare account first (Setup).")
        return f"/accounts/{self.account_id}"

    # ------------------------------------------------------------ token, accounts, zones
    def verify_token(self):
        """Works for user tokens and for account-owned tokens."""
        try:
            return self.call("GET", "/user/tokens/verify")
        except CFError as ex:
            if self.account_id:
                return self.call("GET", f"/accounts/{self.account_id}/tokens/verify")
            raise ex

    def accounts(self):
        return self.paged("/accounts", per_page=50)

    def zones(self):
        p = {"account.id": self.account_id} if self.account_id else None
        return self.paged("/zones", params=p, per_page=50)

    def check_permissions(self, zone_id=None):
        """Tries one harmless READ per feature and reports what the token can do. Nothing is changed."""
        a = self.account_id
        probes = [("Accounts & zones", "GET", "/zones", {"per_page": 5})]
        if a:
            probes += [
                ("Tunnels", "GET", f"/accounts/{a}/cfd_tunnel", {"per_page": 5, "is_deleted": "false"}),
                ("R2 storage", "GET", f"/accounts/{a}/r2/buckets", None),
                ("Pages", "GET", f"/accounts/{a}/pages/projects", None),
                ("Workers AI", "GET", f"/accounts/{a}/ai/models/search", {"per_page": 1}),
                ("Zero Trust Access", "GET", f"/accounts/{a}/access/apps", None),
                ("Turnstile", "GET", f"/accounts/{a}/challenges/widgets", {"per_page": 5}),
                ("Workers", "GET", f"/accounts/{a}/workers/scripts", None),
            ]
        if zone_id:
            probes += [
                ("DNS", "GET", f"/zones/{zone_id}/dns_records", {"per_page": 5}),
                ("Zone settings", "GET", f"/zones/{zone_id}/settings/ssl", None),
                ("Firewall rules (WAF)", "GET", f"/zones/{zone_id}/rulesets", None),
                ("Email Routing", "GET", f"/zones/{zone_id}/email/routing", None),
            ]
        out = []
        for name, m, path, params in probes:
            try:
                self.call(m, path, params=params, full=True)
                out.append((name, True, "OK"))
            except CFError as ex:
                out.append((name, False, "No permission" if ex.status in (401, 403) else str(ex).split("\n")[0]))
            except net.Offline as ex:
                out.append((name, False, f"Offline: {ex}"))
        if a:
            try:
                self.graphql("query{viewer{accounts(filter:{accountTag:\"%s\"}){accountTag}}}" % a)
                out.append(("Analytics (GraphQL)", True, "OK"))
            except Exception as ex:
                out.append(("Analytics (GraphQL)", False, str(ex).split("\n")[0]))
        return out

    # ------------------------------------------------------------ DNS
    def dns_list(self, zone_id):
        return self.paged(f"/zones/{zone_id}/dns_records", per_page=100)

    def dns_create(self, zone_id, rec):
        return self.call("POST", f"/zones/{zone_id}/dns_records", body=_clean_record(rec))

    def dns_update(self, zone_id, rid, rec):
        return self.call("PATCH", f"/zones/{zone_id}/dns_records/{rid}", body=_clean_record(rec))

    def dns_delete(self, zone_id, rid):
        return self.call("DELETE", f"/zones/{zone_id}/dns_records/{rid}")

    # ------------------------------------------------------------ zone settings / cache
    def setting(self, zone_id, name):
        return (self.call("GET", f"/zones/{zone_id}/settings/{name}") or {}).get("value")

    def set_setting(self, zone_id, name, value):
        return self.call("PATCH", f"/zones/{zone_id}/settings/{name}", body={"value": value})

    def purge_everything(self, zone_id):
        return self.call("POST", f"/zones/{zone_id}/purge_cache", body={"purge_everything": True})

    def purge_urls(self, zone_id, urls):
        urls = [u.strip() for u in urls if u.strip()]
        out = None
        for i in range(0, len(urls), 30):                    # 30 URLs per call on the free plan
            out = self.call("POST", f"/zones/{zone_id}/purge_cache", body={"files": urls[i:i + 30]})
        return out

    # ------------------------------------------------------------ tunnels
    def tunnels(self):
        return self.paged(f"{self._acct()}/cfd_tunnel", params={"is_deleted": "false"}, per_page=50)

    def tunnel_create(self, name):
        return self.call("POST", f"{self._acct()}/cfd_tunnel",
                         body={"name": name, "config_src": "cloudflare"})

    def tunnel_token(self, tid):
        return self.call("GET", f"{self._acct()}/cfd_tunnel/{tid}/token")

    def tunnel_get(self, tid):
        return self.call("GET", f"{self._acct()}/cfd_tunnel/{tid}")

    def tunnel_config(self, tid):
        return (self.call("GET", f"{self._acct()}/cfd_tunnel/{tid}/configurations") or {}).get("config") or {}

    def tunnel_set_ingress(self, tid, routes):
        """routes: [(hostname, service)].  A catch-all 404 is always added last."""
        ingress = [{"hostname": h, "service": s, "originRequest": {}} for h, s in routes if h and s]
        ingress.append({"service": "http_status:404"})
        return self.call("PUT", f"{self._acct()}/cfd_tunnel/{tid}/configurations",
                         body={"config": {"ingress": ingress}})

    def tunnel_delete(self, tid):
        return self.call("DELETE", f"{self._acct()}/cfd_tunnel/{tid}")

    # ------------------------------------------------------------ firewall (rulesets)
    def phase_rules(self, zone_id, phase):
        try:
            rs = self.call("GET", f"/zones/{zone_id}/rulesets/phases/{phase}/entrypoint")
        except CFError as ex:
            if ex.status == 404:
                return None, []
            raise
        return rs.get("id"), rs.get("rules") or []

    def add_phase_rule(self, zone_id, phase, rule):
        rid, _ = self.phase_rules(zone_id, phase)
        if rid:
            return self.call("POST", f"/zones/{zone_id}/rulesets/{rid}/rules", body=rule)
        return self.call("PUT", f"/zones/{zone_id}/rulesets/phases/{phase}/entrypoint", body={"rules": [rule]})

    def delete_phase_rule(self, zone_id, ruleset_id, rule_id):
        return self.call("DELETE", f"/zones/{zone_id}/rulesets/{ruleset_id}/rules/{rule_id}")

    # ------------------------------------------------------------ Zero Trust Access
    def access_org(self):
        return self.call("GET", f"{self._acct()}/access/organizations")

    def access_idps(self):
        return self.call("GET", f"{self._acct()}/access/identity_providers") or []

    def ensure_otp_idp(self):
        for p in self.access_idps():
            if p.get("type") == "onetimepin":
                return p
        return self.call("POST", f"{self._acct()}/access/identity_providers",
                         body={"name": "One-time PIN", "type": "onetimepin", "config": {}})

    def access_apps(self):
        return self.call("GET", f"{self._acct()}/access/apps") or []

    def access_protect(self, domain_path, emails, name=None):
        otp = self.ensure_otp_idp()
        include = [{"email": {"email": e.strip()}} for e in emails if e.strip()]
        if not include:
            raise CFError("Add at least one email address that's allowed in.")
        return self.call("POST", f"{self._acct()}/access/apps", body={
            "name": name or f"Protect {domain_path}", "domain": domain_path, "type": "self_hosted",
            "session_duration": "24h", "allowed_idps": [otp.get("id")] if otp.get("id") else [],
            "auto_redirect_to_identity": True,
            "policies": [{"name": "Allowed emails", "decision": "allow", "include": include, "precedence": 1}]})

    def access_delete(self, app_id):
        return self.call("DELETE", f"{self._acct()}/access/apps/{app_id}")

    # ------------------------------------------------------------ Turnstile
    def turnstile_list(self):
        return self.paged(f"{self._acct()}/challenges/widgets", per_page=25)

    def turnstile_create(self, name, domains, mode="managed"):
        return self.call("POST", f"{self._acct()}/challenges/widgets",
                         body={"name": name, "domains": domains, "mode": mode})

    # ------------------------------------------------------------ R2 (bucket level; objects go through s3r2.py)
    def r2_buckets(self):
        return (self.call("GET", f"{self._acct()}/r2/buckets") or {}).get("buckets") or []

    def r2_create_bucket(self, name):
        return self.call("POST", f"{self._acct()}/r2/buckets", body={"name": name})

    def r2_domains(self, bucket):
        out = {"custom": [], "managed": None}
        try:
            out["custom"] = (self.call("GET", f"{self._acct()}/r2/buckets/{bucket}/domains/custom") or {}).get(
                "domains") or []
        except CFError:
            pass
        try:
            out["managed"] = self.call("GET", f"{self._acct()}/r2/buckets/{bucket}/domains/managed")
        except CFError:
            pass
        return out

    # ------------------------------------------------------------ Pages / Workers
    def pages_projects(self):
        return self.call("GET", f"{self._acct()}/pages/projects") or []

    def pages_create_project(self, name, branch="main"):
        return self.call("POST", f"{self._acct()}/pages/projects", body={"name": name, "production_branch": branch})

    def pages_deployments(self, project):
        return self.call("GET", f"{self._acct()}/pages/projects/{project}/deployments") or []

    def pages_rollback(self, project, deployment_id):
        return self.call("POST", f"{self._acct()}/pages/projects/{project}/deployments/{deployment_id}/rollback")

    def pages_upload_token(self, project):
        return (self.call("GET", f"{self._acct()}/pages/projects/{project}/upload-token") or {}).get("jwt")

    def pages_create_deployment(self, project, manifest, branch="main", files=None,
                                message="Deployed with Tony Ford's CloudFlare Server Panel"):
        body, ctype = multipart({"manifest": json.dumps(manifest), "branch": branch, "commit_message": message},
                                files)
        return self.call("POST", f"{self._acct()}/pages/projects/{project}/deployments", data=body,
                         headers={"Content-Type": ctype})

    def workers_scripts(self):
        return self.call("GET", f"{self._acct()}/workers/scripts") or []

    # ------------------------------------------------------------ Email Routing (view only)
    def email_routing(self, zone_id):
        out = {"settings": None, "rules": [], "addresses": []}
        out["settings"] = self.call("GET", f"/zones/{zone_id}/email/routing")
        try:
            out["rules"] = self.call("GET", f"/zones/{zone_id}/email/routing/rules") or []
        except CFError:
            pass
        if self.account_id:
            try:
                out["addresses"] = self.call("GET", f"{self._acct()}/email/routing/addresses") or []
            except CFError:
                pass
        return out

    # ------------------------------------------------------------ GraphQL analytics (free)
    def graphql(self, query, variables=None):
        j = self.call("POST", "/graphql", body={"query": query, "variables": variables or {}}, full=True)
        if j.get("errors"):
            raise CFError("; ".join(e.get("message", "") for e in j["errors"]))
        return j.get("data") or {}

    def zone_analytics(self, zone_id, days=7):
        end = date.today()
        start = end - timedelta(days=max(1, days) - 1)
        q = """query($z:String!,$s:Date!,$e:Date!){viewer{zones(filter:{zoneTag:$z}){
          httpRequests1dGroups(limit:100,filter:{date_geq:$s,date_leq:$e},orderBy:[date_ASC]){
            dimensions{date} sum{requests bytes cachedRequests cachedBytes threats pageViews} uniq{uniques}}}}}"""
        d = self.graphql(q, {"z": zone_id, "s": start.isoformat(), "e": end.isoformat()})
        zones = (d.get("viewer") or {}).get("zones") or []
        rows = (zones[0].get("httpRequests1dGroups") if zones else []) or []
        return [{"date": r["dimensions"]["date"], **r["sum"], "uniques": (r.get("uniq") or {}).get("uniques", 0)}
                for r in rows]

    def r2_usage(self):
        """Storage (latest) and this month's Class A / Class B operations, for the free-tier meter."""
        now = datetime.now(timezone.utc)
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        q = """query($a:String!,$s:Time!,$e:Time!){viewer{accounts(filter:{accountTag:$a}){
          r2StorageAdaptiveGroups(limit:1000,filter:{datetime_geq:$s,datetime_leq:$e},orderBy:[datetime_DESC]){
            max{payloadSize metadataSize objectCount} dimensions{bucketName datetime}}
          r2OperationsAdaptiveGroups(limit:1000,filter:{datetime_geq:$s,datetime_leq:$e}){
            sum{requests} dimensions{actionType}}}}}"""
        d = self.graphql(q, {"a": self.account_id, "s": month_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                             "e": now.strftime("%Y-%m-%dT%H:%M:%SZ")})
        acc = ((d.get("viewer") or {}).get("accounts") or [{}])[0]
        latest = {}
        for g in acc.get("r2StorageAdaptiveGroups") or []:
            b = g["dimensions"]["bucketName"]
            if b not in latest:                              # newest first
                latest[b] = g["max"]
        storage = sum((v.get("payloadSize") or 0) + (v.get("metadataSize") or 0) for v in latest.values())
        a_ops = b_ops = 0
        for g in acc.get("r2OperationsAdaptiveGroups") or []:
            n = (g.get("sum") or {}).get("requests") or 0
            if g["dimensions"]["actionType"] in CLASS_A:
                a_ops += n
            elif g["dimensions"]["actionType"] in CLASS_B:
                b_ops += n
        return {"storage_bytes": storage, "class_a": a_ops, "class_b": b_ops, "buckets": latest}

    def ai_neurons_today(self):
        """Cloudflare's own count of Workers AI neurons for today (UTC). None if it can't be read."""
        day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        q = ("query($a:String!,$d:Date!){viewer{accounts(filter:{accountTag:$a})"
             "{aiInferenceAdaptiveGroups(limit:200,filter:{date:$d}){sum{totalNeurons}}}}}")
        try:
            d = self.graphql(q, {"a": self.account_id, "d": day})
        except Exception:
            return None
        acc = ((d.get("viewer") or {}).get("accounts") or [{}])[0]
        return sum(float((g.get("sum") or {}).get("totalNeurons") or 0)
                   for g in acc.get("aiInferenceAdaptiveGroups") or [])

    # ------------------------------------------------------------ Workers AI
    def ai_run(self, model, messages, max_tokens=700):
        return self.call("POST", f"{self._acct()}/ai/run/{model}",
                         body={"messages": messages, "max_tokens": max_tokens})


CLASS_A = {"ListBuckets", "PutBucket", "ListObjects", "PutObject", "CopyObject", "CompleteMultipartUpload",
           "CreateMultipartUpload", "UploadPart", "UploadPartCopy", "ListMultipartUploads", "ListParts",
           "PutBucketEncryption", "PutBucketCors", "PutBucketLifecycleConfiguration", "LifecycleStorageTierTransition"}
CLASS_B = {"HeadBucket", "HeadObject", "GetObject", "UsageSummary", "GetBucketEncryption", "GetBucketLocation",
           "GetBucketCors", "GetBucketLifecycleConfiguration"}

# Free-tier numbers (monthly for R2). Shown in the app with a warning before anything goes past them.
R2_FREE = {"storage_bytes": 10 * 1000 ** 3, "class_a": 1_000_000, "class_b": 10_000_000}


def _clean_record(rec):
    out = {"type": rec["type"].upper(), "name": rec["name"].strip(), "content": str(rec["content"]).strip(),
           "ttl": int(rec.get("ttl") or 1)}
    if out["type"] in ("A", "AAAA", "CNAME"):
        out["proxied"] = bool(rec.get("proxied"))
    if out["type"] in ("MX",):
        out["priority"] = int(rec.get("priority") or 10)
    if rec.get("comment"):
        out["comment"] = rec["comment"]
    return out


def multipart(fields, files=None):
    """Small multipart/form-data encoder. files: {name: (filename, bytes, content_type)}."""
    boundary = "----TonyFordPanel" + uuid.uuid4().hex
    parts = []
    for k, v in fields.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n'.encode() +
                     str(v).encode("utf-8") + b"\r\n")
    for k, (fn, data, ctype) in (files or {}).items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; filename="{fn}"\r\n'
                     f"Content-Type: {ctype}\r\n\r\n".encode() + data + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"
