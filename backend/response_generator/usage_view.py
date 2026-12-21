from datetime import datetime, time, timedelta

from django.db.models import Avg, Count, Q, Sum
from django.db.models.functions import TruncDate, TruncHour
from django.http import JsonResponse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache

from authentication.console_auth import is_console_authorized
from .models import LLMRequestMetric


@method_decorator(never_cache, name="dispatch")
class LLMUsageView(View):
    """Return prompt-free LLM usage analytics to authorized console administrators."""

    def get(self, request):
        if not is_console_authorized(request):
            return JsonResponse({"error": "Admin credentials required"}, status=403)

        now = timezone.now()
        since_24h = now - timedelta(hours=24)
        since_7d = now - timedelta(days=7)
        current_tz = timezone.get_current_timezone()
        now_local = now.astimezone(current_tz)
        current_hour = now_local.replace(minute=0, second=0, microsecond=0)
        hour_starts = [current_hour - timedelta(hours=offset) for offset in range(23, -1, -1)]
        today_local = now_local.date()
        day_starts = [today_local - timedelta(days=offset) for offset in range(6, -1, -1)]
        seven_day_window_start = datetime.combine(day_starts[0], time.min, tzinfo=current_tz)
        current_metrics = LLMRequestMetric.objects.filter(created_at__gte=since_24h)
        summary = current_metrics.aggregate(
            requests=Count("id"),
            successes=Count("id", filter=Q(status="success")),
            failures=Count("id", filter=Q(status="error")),
            rate_limited=Count("id", filter=Q(status="rate_limited")),
            input_tokens=Sum("input_tokens"),
            output_tokens=Sum("output_tokens"),
            average_latency_ms=Avg("duration_ms"),
        )

        model_usage = list(
            LLMRequestMetric.objects.filter(created_at__gte=since_7d)
            .values("provider", "model")
            .annotate(
                requests=Count("id"),
                successes=Count("id", filter=Q(status="success")),
                failures=Count("id", filter=Q(status="error")),
                rate_limited=Count("id", filter=Q(status="rate_limited")),
                input_tokens=Sum("input_tokens"),
                output_tokens=Sum("output_tokens"),
                average_latency_ms=Avg("duration_ms"),
            )
            .order_by("-requests", "provider", "model")[:25]
        )
        for row in model_usage:
            row["input_tokens"] = row["input_tokens"] or 0
            row["output_tokens"] = row["output_tokens"] or 0
            row["average_latency_ms"] = (
                round(row["average_latency_ms"], 1)
                if row["average_latency_ms"] is not None
                else 0
            )

        hourly_rows = (
            LLMRequestMetric.objects.filter(created_at__gte=hour_starts[0])
            .annotate(hour=TruncHour("created_at", tzinfo=current_tz))
            .values("hour")
            .annotate(
                requests=Count("id"),
                successes=Count("id", filter=Q(status="success")),
                failures=Count("id", filter=Q(status="error")),
                rate_limited=Count("id", filter=Q(status="rate_limited")),
                input_tokens=Sum("input_tokens"),
                output_tokens=Sum("output_tokens"),
                average_latency_ms=Avg("duration_ms"),
            )
        )
        hourly_by_key = {}
        for row in hourly_rows:
            bucket = row["hour"]
            if bucket is None:
                continue
            if timezone.is_naive(bucket):
                bucket = timezone.make_aware(bucket, current_tz)
            bucket_local = bucket.astimezone(current_tz).replace(minute=0, second=0, microsecond=0)
            hourly_by_key[bucket_local.isoformat()] = row

        hourly_usage = []
        for h_start in hour_starts:
            row = hourly_by_key.get(h_start.isoformat())
            hourly_usage.append({
                "hour": h_start.isoformat(),
                "label": h_start.strftime("%H:%M"),
                "requests": row["requests"] if row else 0,
                "successes": row["successes"] if row else 0,
                "failures": row["failures"] if row else 0,
                "rate_limited": row["rate_limited"] if row else 0,
                "input_tokens": (row["input_tokens"] or 0) if row else 0,
                "output_tokens": (row["output_tokens"] or 0) if row else 0,
                "average_latency_ms": (
                    round(row["average_latency_ms"], 1)
                    if row and row["average_latency_ms"] is not None
                    else 0
                ),
            })

        daily_rows = (
            LLMRequestMetric.objects.filter(created_at__gte=seven_day_window_start)
            .annotate(day=TruncDate("created_at", tzinfo=current_tz))
            .values("day")
            .annotate(
                requests=Count("id"),
                successes=Count("id", filter=Q(status="success")),
                failures=Count("id", filter=Q(status="error")),
                rate_limited=Count("id", filter=Q(status="rate_limited")),
                input_tokens=Sum("input_tokens"),
                output_tokens=Sum("output_tokens"),
            )
            .order_by("day")
        )
        daily_by_key = {row["day"].isoformat(): row for row in daily_rows if row["day"] is not None}
        daily_usage = []
        for day_date in day_starts:
            iso = day_date.isoformat()
            row = daily_by_key.get(iso)
            daily_usage.append({
                "day": iso,
                "requests": row["requests"] if row else 0,
                "successes": row["successes"] if row else 0,
                "failures": row["failures"] if row else 0,
                "rate_limited": row["rate_limited"] if row else 0,
                "input_tokens": (row["input_tokens"] or 0) if row else 0,
                "output_tokens": (row["output_tokens"] or 0) if row else 0,
            })

        quota_base = (
            LLMRequestMetric.objects.filter(
                created_at__gte=since_7d,
                provider="groq",
            )
            .exclude(
                rate_limit_limit_requests__isnull=True,
                rate_limit_remaining_requests__isnull=True,
                rate_limit_limit_tokens__isnull=True,
                rate_limit_remaining_tokens__isnull=True,
            )
        )
        quota_models = list(
            quota_base.values_list("provider", "model").order_by().distinct()
        )
        quota_snapshots = []
        for provider, model in quota_models:
            metric = (
                quota_base.filter(provider=provider, model=model)
                .order_by("-created_at")
                .values(
                    "provider",
                    "model",
                    "created_at",
                    "rate_limit_limit_requests",
                    "rate_limit_remaining_requests",
                    "rate_limit_reset_requests",
                    "rate_limit_limit_tokens",
                    "rate_limit_remaining_tokens",
                    "rate_limit_reset_tokens",
                )
                .first()
            )
            if metric:
                metric["observed_at"] = metric.pop("created_at").isoformat()
                quota_snapshots.append(metric)
        quota_snapshots.sort(key=lambda item: item["observed_at"], reverse=True)

        recent_requests = list(
            LLMRequestMetric.objects.filter(created_at__gte=since_24h)
            .order_by("-created_at")
            .values(
                "created_at",
                "provider",
                "model",
                "purpose",
                "status",
                "duration_ms",
                "input_tokens",
                "output_tokens",
                "response_status",
                "error_type",
            )[:30]
        )
        for metric in recent_requests:
            metric["created_at"] = metric["created_at"].isoformat()

        response = JsonResponse({
            "generated_at": now.isoformat(),
            "timezone": str(current_tz),
            "window_start": since_24h.isoformat(),
            "summary": {
                key: (round(value, 1) if key == "average_latency_ms" and value is not None else value or 0)
                for key, value in summary.items()
            },
            "models": model_usage,
            "hourly": hourly_usage,
            "daily": daily_usage,
            "quota_snapshots": quota_snapshots,
            "recent": recent_requests,
        })
        response["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        return response
