"""WeChat Official Account `datacube` T+1 read-only connector.

Covers all 8 official statistics endpoints (verified enterprise/org accounts only;
personal subscription accounts receive errcode 48001):
- datacube/getusersummary   (max span: 7 days)
- datacube/getusercumulate  (max span: 7 days)
- datacube/getuserread      (max span: 3 days)
- datacube/getuserreadhour  (max span: 1 day)
- datacube/getusershare     (max span: 7 days)
- datacube/getusersharehour (max span: 1 day)
- datacube/getarticletotal  (max span: 1 day; auto-iterated)
- datacube/getarticlesummary (max span: 1 day; auto-iterated)

Pairs cleanly with manual WeChat Bean (`wechat_bean`) spend exports to compute
true net follower cost, spillover multiplier (`总增量 ÷ 归因阅读`), and hourly
marginal share-rate decay (`Δ分享 ÷ Δ阅读`).
"""
from __future__ import annotations

from datetime import date, timedelta
import os
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .live_connectors import default_https_transport
from .read_base import HttpTransport, ReadOnlyHttpClient, require_list
from .wechat_mp import reconcile_wechat_metrics

USER_SOURCE_LABELS: Dict[int, str] = {
    0: "其他合计",
    1: "公众号搜索",
    17: "名片分享",
    30: "扫描二维码",
    43: "图文页右上角菜单",
    51: "支付后关注",
    57: "图文页内公众号名称",
    75: "公众号文章广告",
    78: "朋友圈广告",
    100: "微信广告",
    149: "微信广告（历史）",
}

WECHAT_ERRCODE_HINTS: Dict[int, str] = {
    -1: "微信服务端繁忙（-1），请稍后重试。",
    40001: "access_token 无效或过期（40001），请检查 ADOVO_WECHAT_ACCESS_TOKEN 或用 AppID/AppSecret 重新获取。",
    48001: "当前公众号无 datacube 数据接口权限（48001）：个人订阅号不可用，仅限已认证企业/组织主体且需具备对应权限集。",
    61500: "日期格式错误（61500），必须为 YYYY-MM-DD。",
    61501: "查询日期跨度超出接口上限（61501）。",
}


class WeChatDataCubeError(RuntimeError):
    """Structured error carrying WeChat API errcode and Chinese remediation hint."""

    def __init__(self, errcode: int, errmsg: str) -> None:
        self.errcode = int(errcode)
        self.errmsg = errmsg
        hint = WECHAT_ERRCODE_HINTS.get(self.errcode, "WeChat API error %d: %s" % (self.errcode, errmsg))
        super().__init__("%s (errmsg=%s)" % (hint, errmsg))


def _parse_iso_date(value: str) -> date:
    parts = (value or "").strip().split("-")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        raise ValueError("invalid date %r (expected YYYY-MM-DD)" % value)
    return date(int(parts[0]), int(parts[1]), int(parts[2]))


def _chunk_date_range(begin_date: str, end_date: str, max_span_days: int) -> List[Tuple[str, str]]:
    """Split [begin_date, end_date] into inclusive chunks respecting WeChat max span."""
    start = _parse_iso_date(begin_date)
    end = _parse_iso_date(end_date)
    if end < start:
        raise ValueError("end_date %s cannot be before begin_date %s" % (end_date, begin_date))
    step = max(1, int(max_span_days)) - 1
    chunks: List[Tuple[str, str]] = []
    cur = start
    while cur <= end:
        chunk_end = min(end, cur + timedelta(days=step))
        chunks.append((cur.isoformat(), chunk_end.isoformat()))
        cur = chunk_end + timedelta(days=1)
    return chunks


def _check_wechat_error(payload: Mapping[str, Any]) -> None:
    errcode = payload.get("errcode")
    if errcode is not None and int(errcode) != 0:
        raise WeChatDataCubeError(int(errcode), str(payload.get("errmsg") or ""))


def fetch_wechat_access_token(
    *,
    app_id: Optional[str] = None,
    app_secret: Optional[str] = None,
    transport: HttpTransport = default_https_transport,
    base_url: str = "https://api.weixin.qq.com",
) -> str:
    """Exchange AppID + AppSecret (from args or env) for a WeChat Official Account access_token."""
    aid = (app_id or os.environ.get("ADOVO_WECHAT_APP_ID") or "").strip()
    sec = (app_secret or os.environ.get("ADOVO_WECHAT_APP_SECRET") or "").strip()
    if not aid or not sec:
        raise PermissionError(
            "missing WeChat Official Account credentials: configure ADOVO_WECHAT_ACCESS_TOKEN "
            "or both ADOVO_WECHAT_APP_ID and ADOVO_WECHAT_APP_SECRET"
        )
    client = ReadOnlyHttpClient(base_url=base_url, transport=transport, headers={})
    payload = client.request("GET", "cgi-bin/token", params={"grant_type": "client_credential", "appid": aid, "secret": sec})
    _check_wechat_error(payload)
    token = str(payload.get("access_token") or "").strip()
    if not token:
        raise ValueError("field drift in WeChat token response: missing access_token")
    return token


class WeChatDataCubeReadConnector:
    """Read-only client for WeChat Official Account `datacube` T+1 analytics APIs."""

    def __init__(
        self,
        *,
        access_token: Optional[str] = None,
        app_id: Optional[str] = None,
        app_secret: Optional[str] = None,
        transport: HttpTransport = default_https_transport,
        base_url: str = "https://api.weixin.qq.com",
    ) -> None:
        tok = (access_token or os.environ.get("ADOVO_WECHAT_ACCESS_TOKEN") or "").strip()
        if not tok:
            tok = fetch_wechat_access_token(app_id=app_id, app_secret=app_secret, transport=transport, base_url=base_url)
        self.access_token = tok
        self.client = ReadOnlyHttpClient(base_url=base_url, transport=transport, headers={})

    def _query_chunked(self, path: str, begin_date: str, end_date: str, *, max_span_days: int, label: str) -> List[Mapping[str, Any]]:
        collected: List[Mapping[str, Any]] = []
        for c_start, c_end in _chunk_date_range(begin_date, end_date, max_span_days):
            payload = self.client.request(
                "POST",
                path,
                params={"access_token": self.access_token},
                payload={"begin_date": c_start, "end_date": c_end},
            )
            _check_wechat_error(payload)
            rows = require_list(payload, (("list",),), label)
            collected.extend(rows)
        return collected

    def fetch_user_summary(self, *, begin_date: str, end_date: str) -> List[Dict[str, Any]]:
        raw_rows = self._query_chunked("datacube/getusersummary", begin_date, end_date, max_span_days=7, label="WeChat getusersummary")
        out: List[Dict[str, Any]] = []
        for r in raw_rows:
            src = int(r.get("user_source") or 0)
            out.append({
                "ref_date": str(r.get("ref_date") or ""),
                "user_source": src,
                "user_source_label": USER_SOURCE_LABELS.get(src, "渠道_%d" % src),
                "new_user": int(r.get("new_user") or 0),
                "cancel_user": int(r.get("cancel_user") or 0),
            })
        return out

    def fetch_user_cumulate(self, *, begin_date: str, end_date: str) -> List[Dict[str, Any]]:
        raw_rows = self._query_chunked("datacube/getusercumulate", begin_date, end_date, max_span_days=7, label="WeChat getusercumulate")
        return [{"ref_date": str(r.get("ref_date") or ""), "cumulate_user": int(r.get("cumulate_user") or 0)} for r in raw_rows]

    def fetch_user_read(self, *, begin_date: str, end_date: str) -> List[Dict[str, Any]]:
        raw_rows = self._query_chunked("datacube/getuserread", begin_date, end_date, max_span_days=3, label="WeChat getuserread")
        return [
            {
                "ref_date": str(r.get("ref_date") or ""),
                "user_source": int(r.get("user_source") or 0),
                "int_page_read_user": int(r.get("int_page_read_user") or 0),
                "int_page_read_count": int(r.get("int_page_read_count") or 0),
                "ori_page_read_user": int(r.get("ori_page_read_user") or 0),
                "ori_page_read_count": int(r.get("ori_page_read_count") or 0),
                "share_user": int(r.get("share_user") or 0),
                "share_count": int(r.get("share_count") or 0),
                "add_to_fav_user": int(r.get("add_to_fav_user") or 0),
                "add_to_fav_count": int(r.get("add_to_fav_count") or 0),
            }
            for r in raw_rows
        ]

    def fetch_user_read_hour(self, *, ref_date: str) -> List[Dict[str, Any]]:
        raw_rows = self._query_chunked("datacube/getuserreadhour", ref_date, ref_date, max_span_days=1, label="WeChat getuserreadhour")
        return [
            {
                "ref_date": str(r.get("ref_date") or ref_date),
                "ref_hour": int(r.get("ref_hour") or 0),
                "int_page_read_count": int(r.get("int_page_read_count") or 0),
                "int_page_read_user": int(r.get("int_page_read_user") or 0),
                "share_count": int(r.get("share_count") or 0),
                "share_user": int(r.get("share_user") or 0),
            }
            for r in raw_rows
        ]

    def fetch_user_share(self, *, begin_date: str, end_date: str) -> List[Dict[str, Any]]:
        raw_rows = self._query_chunked("datacube/getusershare", begin_date, end_date, max_span_days=7, label="WeChat getusershare")
        return [
            {
                "ref_date": str(r.get("ref_date") or ""),
                "share_scene": int(r.get("share_scene") or 0),
                "share_count": int(r.get("share_count") or 0),
                "share_user": int(r.get("share_user") or 0),
            }
            for r in raw_rows
        ]

    def fetch_user_share_hour(self, *, ref_date: str) -> List[Dict[str, Any]]:
        raw_rows = self._query_chunked("datacube/getusersharehour", ref_date, ref_date, max_span_days=1, label="WeChat getusersharehour")
        return [
            {
                "ref_date": str(r.get("ref_date") or ref_date),
                "ref_hour": int(r.get("ref_hour") or 0),
                "share_scene": int(r.get("share_scene") or 0),
                "share_count": int(r.get("share_count") or 0),
                "share_user": int(r.get("share_user") or 0),
            }
            for r in raw_rows
        ]

    def fetch_article_total(self, *, begin_date: str, end_date: str) -> List[Dict[str, Any]]:
        """Note: legacy endpoint; kept for compatibility with existing published articles."""
        raw_rows = self._query_chunked("datacube/getarticletotal", begin_date, end_date, max_span_days=1, label="WeChat getarticletotal")
        return [dict(r) for r in raw_rows]

    def fetch_article_summary(self, *, begin_date: str, end_date: str) -> List[Dict[str, Any]]:
        raw_rows = self._query_chunked("datacube/getarticlesummary", begin_date, end_date, max_span_days=1, label="WeChat getarticlesummary")
        return [dict(r) for r in raw_rows]

    def fetch_daily_snapshot_bundle(self, *, begin_date: str, end_date: str, include_hourly_date: str = "") -> Dict[str, Any]:
        """Pull a unified T+1 bundle ready to merge with WeChat Bean spend rows."""
        user_summary = self.fetch_user_summary(begin_date=begin_date, end_date=end_date)
        user_cumulate = self.fetch_user_cumulate(begin_date=begin_date, end_date=end_date)
        user_read = self.fetch_user_read(begin_date=begin_date, end_date=end_date)
        user_share = self.fetch_user_share(begin_date=begin_date, end_date=end_date)
        article_total = self.fetch_article_total(begin_date=begin_date, end_date=end_date)
        read_hour = self.fetch_user_read_hour(ref_date=include_hourly_date) if include_hourly_date else []
        share_hour = self.fetch_user_share_hour(ref_date=include_hourly_date) if include_hourly_date else []

        by_date: Dict[str, Dict[str, Any]] = {}

        def _day(d: str) -> Dict[str, Any]:
            return by_date.setdefault(d, {"date": d, "reads": 0, "shares": 0, "follows": 0, "unfollows": 0, "ad_follows": 0, "cumulate_user": None})

        for r in user_summary:
            entry = _day(r["ref_date"])
            entry["follows"] += r["new_user"]
            entry["unfollows"] += r["cancel_user"]
            if r["user_source"] in (75, 78, 100, 149):
                entry["ad_follows"] += r["new_user"]
        for r in user_cumulate:
            _day(r["ref_date"])["cumulate_user"] = r["cumulate_user"]
        for r in user_read:
            entry = _day(r["ref_date"])
            entry["reads"] += r["int_page_read_count"]
            entry["shares"] += r["share_count"]

        hourly_slices: List[Dict[str, Any]] = []
        if read_hour:
            by_hour: Dict[int, Dict[str, int]] = {}
            for hr in read_hour:
                h = int(hr["ref_hour"])
                slot = by_hour.setdefault(h, {"reads": 0, "shares": 0})
                slot["reads"] += int(hr["int_page_read_count"])
                slot["shares"] += int(hr["share_count"])
            for h in sorted(by_hour):
                hourly_slices.append({"label": "%02d:00" % (h // 100 if h >= 100 else h), "reads": by_hour[h]["reads"], "shares": by_hour[h]["shares"], "is_delta": True})

        return {
            "source": "wechat_datacube_t1",
            "begin_date": begin_date,
            "end_date": end_date,
            "daily_totals": [by_date[d] for d in sorted(by_date)],
            "time_slices": hourly_slices,
            "user_summary": user_summary,
            "user_cumulate": user_cumulate,
            "user_read": user_read,
            "user_share": user_share,
            "article_total": article_total,
            "read_hour": read_hour,
            "share_hour": share_hour,
        }


def merge_datacube_with_bean_spend(
    bundle: Mapping[str, Any],
    *,
    spend_rows: Sequence[Mapping[str, Any]] = (),
    goal: str = "G1_READ",
    baseline_daily_reads: int = 0,
    baseline_daily_follows: int = 0,
    concurrent_orders: Optional[Sequence[Mapping[str, Any]]] = None,
    currency: str = "CNY",
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Join T+1 WeChat `datacube` organic+paid totals with manual WeChat Bean spend rows.

    Returns (merged_rows, reconciled_metrics) carrying automatic `spillover_multiplier`
    and hourly marginal share-rate decay diagnostics.
    """
    spend_by_date: Dict[str, Dict[str, int]] = {}
    for sr in spend_rows or ():
        d = str(sr.get("date") or "").strip()
        slot = spend_by_date.setdefault(d, {"spend_minor": 0, "impressions": 0, "clicks": 0})
        slot["spend_minor"] += int(sr.get("spend_minor") or 0)
        slot["impressions"] += int(sr.get("impressions") or 0)
        slot["clicks"] += int(sr.get("clicks") or sr.get("attributed_reads") or 0)

    daily_totals = list(bundle.get("daily_totals") or [])
    merged_rows: List[Dict[str, Any]] = []
    total_reads_all = 0
    for day in daily_totals:
        d = str(day.get("date") or "")
        sp = spend_by_date.get(d) or {"spend_minor": 0, "impressions": 0, "clicks": 0}
        reads = int(day.get("reads") or 0)
        total_reads_all += reads
        merged_rows.append({
            "date": d,
            "spend_minor": sp["spend_minor"],
            "impressions": sp["impressions"],
            "clicks": sp["clicks"],
            "reads": reads,
            "shares": int(day.get("shares") or 0),
            "follows": int(day.get("follows") or 0),
            "unfollows": int(day.get("unfollows") or 0),
        })

    days_n = max(1, len(daily_totals))
    total_inc_reads = max(0, total_reads_all - baseline_daily_reads * days_n) if baseline_daily_reads > 0 else total_reads_all
    reconciled = reconcile_wechat_metrics(
        merged_rows,
        goal=goal,
        baseline_daily_reads=baseline_daily_reads,
        baseline_daily_follows=baseline_daily_follows,
        total_incremental_reads=total_inc_reads,
        time_slices=bundle.get("time_slices") or None,
        concurrent_orders=concurrent_orders,
        currency=currency,
    )
    return merged_rows, reconciled
