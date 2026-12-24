from collections import Counter, defaultdict
from datetime import datetime, time, timedelta
import uuid

from django.contrib.auth import get_user_model
from django.db.models import Avg, Count, Max, Min, Q, Sum
from django.db.models.functions import TruncDate
from django.http import JsonResponse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache

from memory.models import Persona, PersonaChatMessage
from response_generator.models import LLMRequestMetric
from .console_auth import is_console_authorized

User = get_user_model()

GUEST_IDENTIFIERS = {"", "guest", "anonymous"}


def _is_registered_identifier(identifier: str | None) -> bool:
    if not identifier:
        return False
    return str(identifier).strip().lower() not in GUEST_IDENTIFIERS


def _parse_range(raw_range: str | None) -> str:
    value = (raw_range or "7d").strip().lower()
    if value in ("24h", "7d", "30d", "all"):
        return value
    return "7d"


def _safe_rate(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return round((numerator / denominator) * 100.0, 1)


def _valid_uuids(raw_ids) -> list[uuid.UUID]:
    parsed = []
    for raw in raw_ids:
        if not raw:
            continue
        try:
            parsed.append(uuid.UUID(str(raw)))
        except (ValueError, TypeError):
            continue
    return parsed


def _normalize_date(value, current_tz):
    if value is None:
        return None
    if hasattr(value, "tzinfo") and value.tzinfo is not None:
        return value.astimezone(current_tz).date()
    return value


@method_decorator(never_cache, name="dispatch")
class AdminEngagementAnalyticsView(View):
    """
    Admin analytics endpoint returning persona popularity and user retention/return metrics.
    Reads only lightweight metadata columns (no message text, prompts, or base64 images).
    """

    def get(self, request):
        if not is_console_authorized(request):
            return JsonResponse({"error": "Admin credentials required"}, status=403)

        now = timezone.now()
        current_tz = timezone.get_current_timezone()
        now_local = now.astimezone(current_tz)
        today_local = now_local.date()

        range_key = _parse_range(request.GET.get("range"))
        if range_key == "24h":
            range_start = now - timedelta(hours=24)
            chart_days = 14
        elif range_key == "7d":
            range_start = datetime.combine(today_local - timedelta(days=6), time.min, tzinfo=current_tz)
            chart_days = 14
        elif range_key == "30d":
            range_start = datetime.combine(today_local - timedelta(days=29), time.min, tzinfo=current_tz)
            chart_days = 30
        else:
            range_start = None
            chart_days = 30

        since_24h = now - timedelta(hours=24)
        since_7d = datetime.combine(today_local - timedelta(days=6), time.min, tzinfo=current_tz)
        since_30d = datetime.combine(today_local - timedelta(days=29), time.min, tzinfo=current_tz)
        chart_start_date = today_local - timedelta(days=chart_days - 1)
        range_start_date = (
            range_start.astimezone(current_tz).date() if range_start is not None else None
        )

        # 1. Build complete per-user active calendar days from BOTH PersonaChatMessage (sender=user)
        #    and attributed LLMRequestMetric rows (so cleared chats still count as return activity).
        user_active_days: dict[str, set] = defaultdict(set)
        user_first_seen_at: dict[str, datetime] = {}
        user_last_active_at: dict[str, datetime] = {}
        user_total_messages: Counter[str] = Counter()
        user_range_messages: Counter[str] = Counter()
        user_range_active_days: dict[str, set] = defaultdict(set)
        user_persona_messages: dict[str, Counter[str]] = defaultdict(Counter)
        user_recent_24h: set[str] = set()
        user_recent_7d: set[str] = set()
        user_recent_30d: set[str] = set()
        user_today: set[str] = set()
        daily_message_counts: Counter = Counter()

        def _touch_user_ts(uid: str, first_ts, last_ts):
            if first_ts is not None:
                if uid not in user_first_seen_at or first_ts < user_first_seen_at[uid]:
                    user_first_seen_at[uid] = first_ts
            if last_ts is not None:
                if uid not in user_last_active_at or last_ts > user_last_active_at[uid]:
                    user_last_active_at[uid] = last_ts
                if last_ts >= since_24h:
                    user_recent_24h.add(uid)
                if last_ts >= since_7d:
                    user_recent_7d.add(uid)
                if last_ts >= since_30d:
                    user_recent_30d.add(uid)

        # Query A: User activity by (user_identifier, day) from PersonaChatMessage (sender='user')
        msg_user_day_rows = (
            PersonaChatMessage.objects.filter(sender="user")
            .annotate(day=TruncDate("created_at", tzinfo=current_tz))
            .values("user_identifier", "day")
            .annotate(cnt=Count("id"), first_ts=Min("created_at"), last_ts=Max("created_at"))
        )
        total_messages_all_time = 0
        for row in msg_user_day_rows:
            uid = str(row["user_identifier"] or "").strip()
            day = _normalize_date(row["day"], current_tz)
            cnt = int(row["cnt"] or 0)
            total_messages_all_time += cnt
            if day is not None and day >= chart_start_date:
                daily_message_counts[day] += cnt
            if not _is_registered_identifier(uid):
                continue
            user_total_messages[uid] += cnt
            if day is not None:
                user_active_days[uid].add(day)
                if day == today_local:
                    user_today.add(uid)
                if range_start_date is None or day >= range_start_date:
                    user_range_active_days[uid].add(day)
            _touch_user_ts(uid, row["first_ts"], row["last_ts"])

        # Query B: Supplement active days from attributed LLMRequestMetric rows (covers cleared chats)
        llm_user_day_rows = (
            LLMRequestMetric.objects.exclude(user_identifier="")
            .annotate(day=TruncDate("created_at", tzinfo=current_tz))
            .values("user_identifier", "day")
            .annotate(last_ts=Max("created_at"))
        )
        for row in llm_user_day_rows:
            uid = str(row["user_identifier"] or "").strip()
            if not _is_registered_identifier(uid):
                continue
            day = _normalize_date(row["day"], current_tz)
            if day is not None:
                user_active_days[uid].add(day)
                if day == today_local:
                    user_today.add(uid)
                if range_start_date is None or day >= range_start_date:
                    user_range_active_days[uid].add(day)
            _touch_user_ts(uid, row["last_ts"], row["last_ts"])

        # Exact 24h rolling window active users (when range_key == '24h' or for DAU KPI)
        msg_24h_users = set(
            PersonaChatMessage.objects.filter(sender="user", created_at__gte=since_24h)
            .values_list("user_identifier", flat=True)
            .distinct()
        )
        llm_24h_users = set(
            LLMRequestMetric.objects.filter(created_at__gte=since_24h)
            .exclude(user_identifier="")
            .values_list("user_identifier", flat=True)
            .distinct()
        )
        dau_users = {str(u).strip() for u in (msg_24h_users | llm_24h_users) if _is_registered_identifier(u)}
        user_recent_24h |= dau_users

        # Also ensure exact rolling range membership for WAU/MAU & range_key == '24h'
        msg_7d_users = set(
            PersonaChatMessage.objects.filter(sender="user", created_at__gte=since_7d)
            .values_list("user_identifier", flat=True)
            .distinct()
        )
        llm_7d_users = set(
            LLMRequestMetric.objects.filter(created_at__gte=since_7d)
            .exclude(user_identifier="")
            .values_list("user_identifier", flat=True)
            .distinct()
        )
        wau_users = {str(u).strip() for u in (msg_7d_users | llm_7d_users) if _is_registered_identifier(u)}

        msg_30d_users = set(
            PersonaChatMessage.objects.filter(sender="user", created_at__gte=since_30d)
            .values_list("user_identifier", flat=True)
            .distinct()
        )
        llm_30d_users = set(
            LLMRequestMetric.objects.filter(created_at__gte=since_30d)
            .exclude(user_identifier="")
            .values_list("user_identifier", flat=True)
            .distinct()
        )
        mau_users = {str(u).strip() for u in (msg_30d_users | llm_30d_users) if _is_registered_identifier(u)}

        # Compute registered User metadata for all active users (exclude deleted/unlinked? keep count honest)
        all_chat_user_ids = list(user_active_days.keys())
        users_by_id = {
            str(u["id"]): u
            for u in User.objects.filter(id__in=all_chat_user_ids).values(
                "id",
                "name",
                "email",
                "username",
                "auth_provider",
                "created_at",
            )
        }
        registered_chat_user_ids = set(users_by_id.keys())

        # Restrict KPI sets to real existing registered accounts so deleted/anonymous rows never inflate counts
        dau_users &= registered_chat_user_ids
        wau_users &= registered_chat_user_ids
        mau_users &= registered_chat_user_ids
        user_today &= registered_chat_user_ids

        # Total registered users & new signups in range
        total_registered_users = User.objects.count()
        if range_start is not None:
            new_users_in_range = User.objects.filter(created_at__gte=range_start).count()
        else:
            new_users_in_range = total_registered_users

        # 2. Retention & returning user metrics
        users_who_chatted = len(registered_chat_user_ids)
        returning_users_all_time = 0
        power_users_3plus = 0
        total_active_day_sum = 0

        dist_1 = 0
        dist_2_3 = 0
        dist_4_7 = 0
        dist_8_plus = 0

        retention_windows = {
            1: {"eligible": 0, "returned": 0},
            3: {"eligible": 0, "returned": 0},
            7: {"eligible": 0, "returned": 0},
            30: {"eligible": 0, "returned": 0},
        }
        user_first_day: dict[str, object] = {}

        for uid in registered_chat_user_ids:
            days = user_active_days[uid]
            day_count = len(days)
            total_active_day_sum += day_count
            first_day = min(days)
            last_day = max(days)
            user_first_day[uid] = first_day

            if day_count >= 2:
                returning_users_all_time += 1
            if day_count >= 3:
                power_users_3plus += 1

            if day_count == 1:
                dist_1 += 1
            elif day_count <= 3:
                dist_2_3 += 1
            elif day_count <= 7:
                dist_4_7 += 1
            else:
                dist_8_plus += 1

            span_days = (last_day - first_day).days
            age_days = (today_local - first_day).days
            for threshold, bucket in retention_windows.items():
                if age_days >= threshold:
                    bucket["eligible"] += 1
                    if span_days >= threshold:
                        bucket["returned"] += 1

        if range_key == "24h":
            active_in_range_ids = set(dau_users)
        elif range_key == "7d":
            active_in_range_ids = set(wau_users)
        elif range_key == "30d":
            active_in_range_ids = set(mau_users)
        else:
            active_in_range_ids = set(registered_chat_user_ids)

        returning_in_range_ids = set()
        for uid in active_in_range_ids:
            days = user_active_days[uid]
            if len(days) >= 2:
                returning_in_range_ids.add(uid)
            elif range_start_date is not None and min(days) < range_start_date:
                returning_in_range_ids.add(uid)

        active_users_in_range = len(active_in_range_ids)
        returning_users_in_range = len(returning_in_range_ids)
        new_chatters_in_range = max(0, active_users_in_range - returning_users_in_range)

        # Daily New vs Returning stacked bar series
        daily_new_counts: Counter = Counter()
        daily_returning_counts: Counter = Counter()
        for uid in registered_chat_user_ids:
            first_day = user_first_day[uid]
            for day in user_active_days[uid]:
                if day < chart_start_date or day > today_local:
                    continue
                if day == first_day:
                    daily_new_counts[day] += 1
                else:
                    daily_returning_counts[day] += 1

        daily_activity = []
        for offset in range(chart_days - 1, -1, -1):
            d = today_local - timedelta(days=offset)
            new_c = daily_new_counts[d]
            ret_c = daily_returning_counts[d]
            daily_activity.append({
                "day": d.isoformat(),
                "label": d.strftime("%m/%d"),
                "new_users": new_c,
                "returning_users": ret_c,
                "active_users": new_c + ret_c,
                "messages": daily_message_counts[d],
            })

        # 3. Persona usage stats (combining PersonaChatMessage + LLMRequestMetric)
        msg_range_qs = PersonaChatMessage.objects.all()
        llm_range_qs = LLMRequestMetric.objects.all()
        if range_start is not None:
            msg_range_qs = msg_range_qs.filter(created_at__gte=range_start)
            llm_range_qs = llm_range_qs.filter(created_at__gte=range_start)

        persona_stats: dict[str, dict] = {}

        def _ensure_persona(pid_key: str, raw_pid: str = "", fallback_name: str = "") -> dict:
            entry = persona_stats.get(pid_key)
            if entry is None:
                entry = {
                    "persona_id": raw_pid,
                    "fallback_name": fallback_name,
                    "user_messages": 0,
                    "bot_messages": 0,
                    "unique_users": set(),
                    "user_days": defaultdict(set),
                    "llm_requests": 0,
                    "llm_tokens": 0,
                    "latency_sum": 0.0,
                    "latency_count": 0,
                    "last_chat_at": None,
                }
                persona_stats[pid_key] = entry
            elif fallback_name and not entry["fallback_name"]:
                entry["fallback_name"] = fallback_name
            return entry

        # Message counts grouped by (persona_identifier, sender)
        persona_msg_rows = (
            msg_range_qs.exclude(persona_identifier="")
            .values("persona_identifier", "sender")
            .annotate(cnt=Count("id"), last_ts=Max("created_at"))
        )
        messages_in_range = 0
        for row in persona_msg_rows:
            pid = str(row["persona_identifier"] or "").strip()
            if not pid:
                continue
            entry = _ensure_persona(pid, raw_pid=pid)
            cnt = int(row["cnt"] or 0)
            if row["sender"] == "user":
                entry["user_messages"] += cnt
                messages_in_range += cnt
            else:
                entry["bot_messages"] += cnt
            last_ts = row["last_ts"]
            if last_ts is not None and (entry["last_chat_at"] is None or last_ts > entry["last_chat_at"]):
                entry["last_chat_at"] = last_ts

        # Guest messages in range
        guest_messages_in_range = msg_range_qs.filter(sender="user").filter(
            Q(user_identifier="") | Q(user_identifier__iexact="guest") | Q(user_identifier__iexact="anonymous")
        ).count()

        # User <-> Persona counts in range (for per-user favorite persona & per-persona unique/returning users)
        persona_user_day_rows = (
            msg_range_qs.filter(sender="user")
            .exclude(persona_identifier="")
            .annotate(day=TruncDate("created_at", tzinfo=current_tz))
            .values("persona_identifier", "user_identifier", "day")
            .annotate(cnt=Count("id"))
        )
        for row in persona_user_day_rows:
            pid = str(row["persona_identifier"] or "").strip()
            uid = str(row["user_identifier"] or "").strip()
            if not pid or not _is_registered_identifier(uid):
                continue
            cnt = int(row["cnt"] or 0)
            entry = _ensure_persona(pid, raw_pid=pid)
            if uid in registered_chat_user_ids:
                entry["unique_users"].add(uid)
                day = _normalize_date(row["day"], current_tz)
                if day is not None:
                    entry["user_days"][uid].add(day)
                user_range_messages[uid] += cnt
                user_persona_messages[uid][pid] += cnt

        # LLM usage grouped by (persona_identifier, persona_name)
        llm_persona_rows = (
            llm_range_qs.filter(~Q(persona_identifier="") | ~Q(persona_name=""))
            .values("persona_identifier", "persona_name")
            .annotate(
                requests=Count("id"),
                input_tokens=Sum("input_tokens"),
                output_tokens=Sum("output_tokens"),
                avg_latency=Avg("duration_ms"),
                last_ts=Max("created_at"),
            )
        )
        for row in llm_persona_rows:
            raw_pid = str(row["persona_identifier"] or "").strip()
            raw_name = str(row["persona_name"] or "").strip()
            pid_key = raw_pid or f"name:{raw_name.lower()}"
            entry = _ensure_persona(pid_key, raw_pid=raw_pid, fallback_name=raw_name)
            reqs = int(row["requests"] or 0)
            entry["llm_requests"] += reqs
            entry["llm_tokens"] += int(row["input_tokens"] or 0) + int(row["output_tokens"] or 0)
            if row["avg_latency"] is not None and reqs > 0:
                entry["latency_sum"] += float(row["avg_latency"]) * reqs
                entry["latency_count"] += reqs
            last_ts = row["last_ts"]
            if last_ts is not None and (entry["last_chat_at"] is None or last_ts > entry["last_chat_at"]):
                entry["last_chat_at"] = last_ts

        # LLM tokens per user in range
        user_llm_tokens_in_range: Counter[str] = Counter()
        for row in (
            llm_range_qs.exclude(user_identifier="")
            .values("user_identifier")
            .annotate(in_tok=Sum("input_tokens"), out_tok=Sum("output_tokens"))
        ):
            uid = str(row["user_identifier"] or "").strip()
            if uid in registered_chat_user_ids:
                user_llm_tokens_in_range[uid] = int(row["in_tok"] or 0) + int(row["out_tok"] or 0)

        # All-time favorite persona per user (if user had no messages in current range)
        all_time_user_persona_counts: dict[str, Counter[str]] = defaultdict(Counter)
        for row in (
            PersonaChatMessage.objects.filter(sender="user")
            .exclude(persona_identifier="")
            .values("user_identifier", "persona_identifier")
            .annotate(cnt=Count("id"))
        ):
            uid = str(row["user_identifier"] or "").strip()
            pid = str(row["persona_identifier"] or "").strip()
            if uid in registered_chat_user_ids and pid:
                all_time_user_persona_counts[uid][pid] = int(row["cnt"] or 0)

        # Also check all-time per-(persona, user) active days for returning_users on personas when range == all
        all_persona_ids = {
            e["persona_id"]
            for e in persona_stats.values()
            if e["persona_id"]
        }
        for counts in all_time_user_persona_counts.values():
            all_persona_ids.update(counts.keys())

        persona_uuids = _valid_uuids(all_persona_ids)
        personas_by_id = {
            str(p["id"]): p
            for p in Persona.objects.filter(id__in=persona_uuids).values(
                "id",
                "name",
                "visibility",
                "likes_count",
                "chats_count",
                "publisher_name",
                "publisher_handle",
            )
        }

        total_persona_user_msgs = sum(e["user_messages"] for e in persona_stats.values())
        total_persona_llm_reqs = sum(e["llm_requests"] for e in persona_stats.values())
        use_msg_share = total_persona_user_msgs > 0
        share_denom = total_persona_user_msgs if use_msg_share else max(1, total_persona_llm_reqs)

        top_personas = []
        for entry in persona_stats.values():
            raw_pid = entry["persona_id"]
            p_meta = personas_by_id.get(raw_pid)
            display_name = (
                p_meta["name"]
                if p_meta and p_meta.get("name")
                else (entry["fallback_name"] or (raw_pid[:12] if raw_pid else "Unknown"))
            )
            returning_on_persona = sum(
                1 for dset in entry["user_days"].values() if len(dset) >= 2
            )
            avg_lat = (
                round(entry["latency_sum"] / entry["latency_count"], 1)
                if entry["latency_count"] > 0
                else 0.0
            )
            share_num = entry["user_messages"] if use_msg_share else entry["llm_requests"]
            top_personas.append({
                "persona_id": raw_pid,
                "name": display_name,
                "visibility": p_meta["visibility"] if p_meta else "deleted",
                "creator_name": (p_meta.get("publisher_name") or p_meta.get("publisher_handle") or "") if p_meta else "",
                "user_messages": entry["user_messages"],
                "bot_messages": entry["bot_messages"],
                "unique_users": len(entry["unique_users"]),
                "returning_users": returning_on_persona,
                "llm_requests": entry["llm_requests"],
                "llm_tokens": entry["llm_tokens"],
                "avg_latency_ms": avg_lat,
                "likes_count": int(p_meta["likes_count"] or 0) if p_meta else 0,
                "chats_count": int(p_meta["chats_count"] or 0) if p_meta else 0,
                "share_pct": round((share_num / share_denom) * 100.0, 1) if share_denom > 0 else 0.0,
                "last_chat_at": entry["last_chat_at"].isoformat() if entry["last_chat_at"] else "",
            })

        top_personas.sort(
            key=lambda p: (p["user_messages"], p["llm_requests"], p["unique_users"], p["likes_count"]),
            reverse=True,
        )

        # 4. Returning & engaged users list
        returning_users_list = []
        for uid in registered_chat_user_ids:
            u = users_by_id[uid]
            days = user_active_days[uid]
            day_count = len(days)
            last_ts = user_last_active_at.get(uid)
            fav_counter = all_time_user_persona_counts.get(uid) or user_persona_messages.get(uid)
            fav_name = ""
            if fav_counter:
                fav_pid = fav_counter.most_common(1)[0][0]
                p_meta = personas_by_id.get(fav_pid)
                if p_meta and p_meta.get("name"):
                    fav_name = p_meta["name"]
                elif fav_pid in persona_stats and persona_stats[fav_pid]["fallback_name"]:
                    fav_name = persona_stats[fav_pid]["fallback_name"]
                else:
                    fav_name = fav_pid[:12]

            if day_count >= 3 and uid in wau_users:
                u_status = "power"
            elif day_count >= 2 and uid in mau_users:
                u_status = "returning"
            elif day_count == 1 and uid in wau_users:
                u_status = "new"
            elif uid in mau_users:
                u_status = "returning" if day_count >= 2 else "active"
            else:
                u_status = "inactive"

            returning_users_list.append({
                "user_id": uid,
                "name": u.get("name") or u.get("username") or u.get("email") or uid[:10],
                "email": u.get("email") or "",
                "username": u.get("username") or "",
                "auth_provider": u.get("auth_provider") or "local",
                "joined_at": u["created_at"].isoformat() if u.get("created_at") else "",
                "first_active_day": min(days).isoformat(),
                "last_active_at": last_ts.isoformat() if last_ts else "",
                "active_days": day_count,
                "active_days_in_range": len(user_range_active_days[uid]),
                "messages_in_range": user_range_messages[uid],
                "total_messages": user_total_messages[uid],
                "personas_chatted": len(all_time_user_persona_counts.get(uid, {})),
                "favorite_persona_name": fav_name,
                "is_returning": day_count >= 2,
                "status": u_status,
                "llm_tokens_in_range": user_llm_tokens_in_range[uid],
            })

        returning_users_list.sort(
            key=lambda u: (
                u["active_days"],
                u["messages_in_range"],
                u["total_messages"],
                u["last_active_at"],
            ),
            reverse=True,
        )

        response = JsonResponse({
            "generated_at": now.isoformat(),
            "timezone": str(current_tz),
            "range": range_key,
            "overview": {
                "total_registered_users": total_registered_users,
                "users_who_chatted": users_who_chatted,
                "dau": len(dau_users),
                "today_active": len(user_today),
                "wau": len(wau_users),
                "mau": len(mau_users),
                "new_users_in_range": new_users_in_range,
                "active_users_in_range": active_users_in_range,
                "returning_users_all_time": returning_users_all_time,
                "returning_rate_all_time": _safe_rate(returning_users_all_time, users_who_chatted),
                "returning_users_in_range": returning_users_in_range,
                "new_chatters_in_range": new_chatters_in_range,
                "returning_rate_in_range": _safe_rate(returning_users_in_range, active_users_in_range),
                "messages_in_range": messages_in_range,
                "total_messages_all_time": total_messages_all_time,
                "guest_messages_in_range": guest_messages_in_range,
                "avg_messages_per_active_user": (
                    round(messages_in_range / active_users_in_range, 1)
                    if active_users_in_range > 0
                    else 0.0
                ),
                "avg_active_days_per_chatter": (
                    round(total_active_day_sum / users_who_chatted, 1)
                    if users_who_chatted > 0
                    else 0.0
                ),
                "power_users_3plus_days": power_users_3plus,
                "active_personas_in_range": len(top_personas),
            },
            "retention": {
                "d1": {
                    **retention_windows[1],
                    "rate": _safe_rate(retention_windows[1]["returned"], retention_windows[1]["eligible"]),
                },
                "d3": {
                    **retention_windows[3],
                    "rate": _safe_rate(retention_windows[3]["returned"], retention_windows[3]["eligible"]),
                },
                "d7": {
                    **retention_windows[7],
                    "rate": _safe_rate(retention_windows[7]["returned"], retention_windows[7]["eligible"]),
                },
                "d30": {
                    **retention_windows[30],
                    "rate": _safe_rate(retention_windows[30]["returned"], retention_windows[30]["eligible"]),
                },
                "day_distribution": [
                    {"label": "1 day", "count": dist_1, "pct": _safe_rate(dist_1, users_who_chatted)},
                    {"label": "2-3 days", "count": dist_2_3, "pct": _safe_rate(dist_2_3, users_who_chatted)},
                    {"label": "4-7 days", "count": dist_4_7, "pct": _safe_rate(dist_4_7, users_who_chatted)},
                    {"label": "8+ days", "count": dist_8_plus, "pct": _safe_rate(dist_8_plus, users_who_chatted)},
                ],
            },
            "daily_activity": daily_activity,
            "top_personas": top_personas[:25],
            "returning_users_list": returning_users_list[:50],
        })
        response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        return response
