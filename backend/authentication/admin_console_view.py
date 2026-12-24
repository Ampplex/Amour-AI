from datetime import timedelta
import hmac
from django.views import View
from django.http import HttpResponse
from django.shortcuts import redirect
from django.conf import settings
from django.middleware.csrf import get_token
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.utils.html import escape
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.contrib.auth import get_user_model
from memory.models import Persona, PersonaChatMessage
from response_generator.models import LLMRequestMetric
from .console_auth import CONSOLE_SESSION_KEY, is_console_authenticated

User = get_user_model()

# Exact Closi AI vector emblem (brackets + center node; zero emojis or hearts)
CLOSI_EMBLEM_SVG = """<svg viewBox="-70 -70 442 382" fill="currentColor" aria-hidden="true" class="{cls}">
  <path d="M 202 6 L 197 1 L 194 0 L 109 0 L 105 1 L 102 3 L 56 50 L 3 106 L 0 116 L 0 170 L 2 175 L 6 179 L 8 180 L 53 180 L 57 178 L 60 175 L 62 170 L 62 127 L 64 124 L 64 122 L 117 68 L 125 65 L 150 65 L 155 63 L 190 28 L 201 16 L 203 12 Z"/>
  <path d="M 124 93 L 122 95 L 120 99 L 120 146 L 121 148 L 126 153 L 129 154 L 173 154 L 178 152 L 181 149 L 183 144 L 183 100 L 182 97 L 177 92 L 174 91 L 128 91 Z"/>
  <path d="M 301 71 L 297 67 L 293 65 L 251 65 L 248 66 L 241 72 L 240 76 L 240 120 L 237 126 L 187 177 L 180 180 L 154 180 L 146 183 L 103 226 L 101 231 L 101 234 L 103 238 L 108 242 L 196 242 L 202 239 L 299 141 L 302 134 L 302 74 Z"/>
</svg>"""


@method_decorator(never_cache, name="dispatch")
@method_decorator(sensitive_post_parameters("password"), name="dispatch")
class AdminConsoleWebView(View):
    """
    Production Web Admin Console for Closi AI.
    Accessible at /console/.
    Provides real-time operations metrics, user administration, moderation triage,
    and LLM provider usage telemetry.
    """

    def _login_page(self, request, error: str = "", status_code: int = 200):
        error_html = (
            f'<div class="error" role="alert">{escape(error)}</div>' if error else ""
        )
        csrf_token = get_token(request)
        logo_svg = CLOSI_EMBLEM_SVG.format(cls="logo-mark")
        html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Closi AI — Admin Console Login</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
  <style>
    *, *::before, *::after {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      min-height: 100vh;
      display: grid;
      place-items: center;
      background:
        radial-gradient(circle at 50% 0%, rgba(255, 255, 255, 0.055), transparent 45%),
        #09090b;
      color: #f4f4f5;
      font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
      -webkit-font-smoothing: antialiased;
    }}
    main {{
      width: min(380px, calc(100% - 32px));
      padding: 32px 28px 28px;
      background: #111114;
      border: 1px solid #24242a;
      border-radius: 14px;
      box-shadow: 0 24px 60px rgba(0, 0, 0, 0.55);
    }}
    .brand {{
      display: flex;
      align-items: center;
      gap: 12px;
      margin-bottom: 24px;
    }}
    .logo-tile {{
      width: 38px;
      height: 38px;
      border-radius: 9px;
      background: #000000;
      border: 1px solid #2c2c34;
      display: grid;
      place-items: center;
      color: #ffffff;
      flex-shrink: 0;
    }}
    .logo-mark {{ width: 22px; height: 22px; display: block; }}
    .brand-title {{ font-size: 15px; font-weight: 600; letter-spacing: -0.01em; color: #fafafa; line-height: 1.2; }}
    .brand-sub {{ font-size: 12px; color: #71717a; margin-top: 2px; }}
    h1 {{ margin: 0 0 6px; font-size: 20px; font-weight: 600; letter-spacing: -0.02em; color: #fafafa; }}
    p {{ margin: 0; color: #a1a1aa; font-size: 13px; line-height: 1.5; }}
    label {{ display: block; margin: 22px 0 7px; font-size: 12px; font-weight: 500; color: #d4d4d8; }}
    input {{
      width: 100%;
      padding: 10px 12px;
      font-size: 14px;
      color: #fafafa;
      background: #09090b;
      border: 1px solid #2e2e36;
      border-radius: 8px;
      outline: none;
      transition: border-color 120ms ease, box-shadow 120ms ease;
    }}
    input:focus {{
      border-color: #52525b;
      box-shadow: 0 0 0 3px rgba(255, 255, 255, 0.06);
    }}
    button {{
      width: 100%;
      margin-top: 16px;
      padding: 10px 14px;
      font-size: 13px;
      font-weight: 600;
      color: #09090b;
      background: #fafafa;
      border: 0;
      border-radius: 8px;
      cursor: pointer;
      transition: background 120ms ease;
    }}
    button:hover {{ background: #e4e4e7; }}
    .error {{
      margin-top: 16px;
      padding: 9px 12px;
      border-radius: 8px;
      font-size: 12.5px;
      color: #fda4af;
      background: rgba(244, 63, 94, 0.08);
      border: 1px solid rgba(244, 63, 94, 0.25);
    }}
    .foot {{
      margin-top: 20px;
      padding-top: 16px;
      border-top: 1px solid #1e1e24;
      font-size: 11px;
      color: #71717a;
      display: flex;
      justify-content: space-between;
    }}
  </style>
</head>
<body>
  <main>
    <div class="brand">
      <div class="logo-tile">{logo_svg}</div>
      <div>
        <div class="brand-title">Closi AI</div>
        <div class="brand-sub">Operations Console</div>
      </div>
    </div>
    <h1>Sign in</h1>
    <p>Enter the administrator console password to access production controls.</p>
    {error_html}
    <form method="post" action="/console/">
      <input type="hidden" name="csrfmiddlewaretoken" value="{csrf_token}">
      <label for="password">Console password</label>
      <input id="password" name="password" type="password" autocomplete="current-password" required autofocus>
      <button type="submit">Continue</button>
    </form>
    <div class="foot">
      <span>Protected session</span>
      <span>closi.online</span>
    </div>
  </main>
</body>
</html>"""
        return HttpResponse(html, status=status_code, content_type="text/html")

    def get(self, request):
        if not is_console_authenticated(request):
            if not settings.CONSOLE_PASSWORD:
                return self._login_page(
                    request,
                    "Console password is not configured on the server.",
                    status_code=503,
                )
            return self._login_page(request)

        csrf_token = get_token(request)
        logo_svg = CLOSI_EMBLEM_SVG.format(cls="w-5 h-5")

        # Server-side summary hydration
        total_users = User.objects.count()
        active_users = User.objects.filter(is_active=True).count()
        verified_users = User.objects.filter(verified_email=True).count()
        staff_users = User.objects.filter(is_staff=True).count()
        superuser_count = User.objects.filter(is_superuser=True).count()
        google_users = User.objects.filter(auth_provider="google").count()
        local_users = User.objects.filter(auth_provider="local").count()
        google_pct = round((google_users / max(total_users, 1)) * 100)
        total_personas = Persona.objects.count()
        public_personas = Persona.objects.filter(visibility="public").count()
        total_chats = PersonaChatMessage.objects.count()
        from memory.models import ContentReport
        total_reports = ContentReport.objects.count()
        pending_reports = ContentReport.objects.filter(status="pending").count()
        llm_requests_24h = LLMRequestMetric.objects.filter(
            created_at__gte=timezone.now() - timedelta(hours=24)
        ).count()
        active_users_7d = (
            PersonaChatMessage.objects.filter(
                sender="user",
                created_at__gte=timezone.now() - timedelta(days=7),
            )
            .exclude(user_identifier="")
            .exclude(user_identifier__iexact="guest")
            .exclude(user_identifier__iexact="anonymous")
            .values("user_identifier")
            .distinct()
            .count()
        )

        html = f"""<!DOCTYPE html>
<html lang="en" class="dark">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Closi AI — Admin Console</title>
  <script src="https://cdn.tailwindcss.com"></script>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
  <script>
    tailwind.config = {{
      darkMode: 'class',
      theme: {{
        extend: {{
          colors: {{
            surface: {{
              base: '#09090b',
              panel: '#111114',
              subtle: '#16161a',
              hover: '#1c1c21',
              border: '#24242a',
              borderStrong: '#32323b',
            }}
          }},
          fontFamily: {{
            sans: ['Inter', '-apple-system', 'BlinkMacSystemFont', 'sans-serif'],
          }}
        }}
      }}
    }}
  </script>
  <style>
    body {{
      background-color: #09090b;
      color: #f4f4f5;
      font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
      -webkit-font-smoothing: antialiased;
    }}
    .tabular-nums {{ font-variant-numeric: tabular-nums; }}
    ::-webkit-scrollbar {{ width: 6px; height: 6px; }}
    ::-webkit-scrollbar-track {{ background: #09090b; }}
    ::-webkit-scrollbar-thumb {{ background: #27272a; border-radius: 4px; }}
    ::-webkit-scrollbar-thumb:hover {{ background: #3f3f46; }}
  </style>
</head>
<body class="min-h-screen bg-surface-base text-zinc-100 flex flex-col">

  <!-- TOP HEADER -->
  <header class="sticky top-0 z-40 border-b border-surface-border bg-surface-base/90 backdrop-blur-md">
    <div class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-14 flex items-center justify-between gap-4">
      <div class="flex items-center gap-3 min-w-0">
        <div class="w-8 h-8 rounded-lg bg-black border border-surface-borderStrong flex items-center justify-center text-white shrink-0">
          {logo_svg}
        </div>
        <div class="flex items-center gap-2.5 min-w-0">
          <span class="font-semibold text-sm tracking-tight text-white">Closi AI</span>
          <span class="text-zinc-600">/</span>
          <span class="text-xs font-medium text-zinc-400 truncate">Live Production Operations</span>
        </div>
        <span class="hidden md:inline-flex items-center gap-1.5 ml-2 px-2 py-0.5 rounded-full text-[10px] font-medium bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
          <span class="w-1.5 h-1.5 rounded-full bg-emerald-400"></span>
          Production
        </span>
      </div>

      <div class="flex items-center gap-2 shrink-0">
        <a href="/admin/" target="_blank" rel="noopener" class="px-3 py-1.5 rounded-md border border-surface-border bg-surface-panel hover:bg-surface-hover transition text-xs font-medium text-zinc-300 inline-flex items-center gap-1.5">
          <span>Django Admin</span>
          <svg class="w-3.5 h-3.5 text-zinc-500" fill="none" stroke="currentColor" stroke-width="1.8" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M14 4h6m0 0v6m0-6L10 14M6 6H5a1 1 0 00-1 1v12a1 1 0 001 1h12a1 1 0 001-1v-1"/></svg>
        </a>
        <form method="post" action="/console/">
          <input type="hidden" name="csrfmiddlewaretoken" value="{csrf_token}">
          <input type="hidden" name="action" value="logout">
          <button type="submit" class="px-3 py-1.5 rounded-md border border-surface-border bg-surface-panel hover:bg-surface-hover transition text-xs font-medium text-zinc-300">
            Sign out
          </button>
        </form>
      </div>
    </div>

    <!-- UNDERLINE TAB BAR -->
    <nav class="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 flex items-center gap-1 overflow-x-auto" aria-label="Console sections">
      <button type="button" onclick="switchTab('users')" id="tab-btn-users" class="tab-btn relative px-3 py-2.5 text-xs font-medium text-white inline-flex items-center gap-2 whitespace-nowrap transition">
        <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" stroke-width="1.8" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M17 20v-2a4 4 0 00-4-4H5a4 4 0 00-4 4v2m8-10a4 4 0 100-8 4 4 0 000 8zm14 10v-2a4 4 0 00-3-3.87m-4-12a4 4 0 010 7.75"/></svg>
        <span>Users</span>
        <span class="tabular-nums text-[10px] px-1.5 py-0.5 rounded bg-zinc-800 text-zinc-300" id="tab-count-users">{total_users}</span>
        <span class="tab-indicator absolute inset-x-0 bottom-0 h-0.5 bg-white"></span>
      </button>
      <button type="button" onclick="switchTab('analytics')" id="tab-btn-analytics" class="tab-btn relative px-3 py-2.5 text-xs font-medium text-zinc-400 hover:text-zinc-200 inline-flex items-center gap-2 whitespace-nowrap transition">
        <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" stroke-width="1.8" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M4 19h16M7 15v-4m5 4V7m5 8v-6"/></svg>
        <span>Usage &amp; Retention</span>
        <span class="tabular-nums text-[10px] px-1.5 py-0.5 rounded bg-zinc-800 text-zinc-300" id="tab-count-analytics">{active_users_7d}</span>
        <span class="tab-indicator hidden absolute inset-x-0 bottom-0 h-0.5 bg-white"></span>
      </button>
      <button type="button" onclick="switchTab('reports')" id="tab-btn-reports" class="tab-btn relative px-3 py-2.5 text-xs font-medium text-zinc-400 hover:text-zinc-200 inline-flex items-center gap-2 whitespace-nowrap transition">
        <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" stroke-width="1.8" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M12 9v4m0 4h.01M10.29 3.86L1.82 18a2 2 0 001.71 3h16.94a2 2 0 001.71-3L13.71 3.86a2 2 0 00-3.42 0z"/></svg>
        <span>Moderation Reports</span>
        <span class="tabular-nums text-[10px] px-1.5 py-0.5 rounded {'bg-amber-500/15 text-amber-400 border border-amber-500/25' if pending_reports else 'bg-zinc-800 text-zinc-400'}" id="tab-count-reports">{pending_reports}</span>
        <span class="tab-indicator hidden absolute inset-x-0 bottom-0 h-0.5 bg-white"></span>
      </button>
      <button type="button" onclick="switchTab('llm')" id="tab-btn-llm" class="tab-btn relative px-3 py-2.5 text-xs font-medium text-zinc-400 hover:text-zinc-200 inline-flex items-center gap-2 whitespace-nowrap transition">
        <svg class="w-3.5 h-3.5" fill="none" stroke="currentColor" stroke-width="1.8" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M3 13h4v8H3zm7-8h4v16h-4zm7 4h4v12h-4z"/></svg>
        <span>LLM Telemetry</span>
        <span class="tabular-nums text-[10px] px-1.5 py-0.5 rounded bg-zinc-800 text-zinc-300" id="tab-count-llm">{llm_requests_24h}</span>
        <span class="tab-indicator hidden absolute inset-x-0 bottom-0 h-0.5 bg-white"></span>
      </button>
    </nav>
  </header>

  <!-- MAIN CONTENT -->
  <main class="flex-1 max-w-7xl w-full mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-6">

    <!-- METRICS STRIP -->
    <section class="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-3">
      <div class="p-4 rounded-xl bg-surface-panel border border-surface-border">
        <p class="text-[11px] font-medium text-zinc-400">Total Users</p>
        <p class="text-2xl font-semibold mt-1.5 text-white tabular-nums" id="stat-total">{total_users}</p>
        <p class="mt-1.5 text-[11px] text-emerald-400 tabular-nums" id="stat-active">{active_users} active</p>
      </div>
      <div class="p-4 rounded-xl bg-surface-panel border border-surface-border">
        <p class="text-[11px] font-medium text-zinc-400">Google OAuth</p>
        <p class="text-2xl font-semibold mt-1.5 text-white tabular-nums" id="stat-google">{google_users}</p>
        <p class="mt-1.5 text-[11px] text-zinc-500 tabular-nums" id="stat-google-pct">{google_pct}% of users</p>
      </div>
      <div class="p-4 rounded-xl bg-surface-panel border border-surface-border">
        <p class="text-[11px] font-medium text-zinc-400">Email Auth</p>
        <p class="text-2xl font-semibold mt-1.5 text-white tabular-nums" id="stat-local">{local_users}</p>
        <p class="mt-1.5 text-[11px] text-zinc-500 tabular-nums" id="stat-verified">{verified_users} verified</p>
      </div>
      <div class="p-4 rounded-xl bg-surface-panel border border-surface-border">
        <p class="text-[11px] font-medium text-zinc-400">Privileged</p>
        <p class="text-2xl font-semibold mt-1.5 text-white tabular-nums" id="stat-staff">{staff_users}</p>
        <p class="mt-1.5 text-[11px] text-zinc-500 tabular-nums" id="stat-superusers">{superuser_count} superuser{'s' if superuser_count != 1 else ''}</p>
      </div>
      <div class="p-4 rounded-xl bg-surface-panel border border-surface-border">
        <p class="text-[11px] font-medium text-zinc-400">Personas</p>
        <p class="text-2xl font-semibold mt-1.5 text-white tabular-nums">{total_personas}</p>
        <p class="mt-1.5 text-[11px] text-zinc-500 tabular-nums">{public_personas} public</p>
      </div>
      <div class="p-4 rounded-xl bg-surface-panel border border-surface-border">
        <p class="text-[11px] font-medium text-zinc-400">Messages</p>
        <p class="text-2xl font-semibold mt-1.5 text-white tabular-nums">{total_chats}</p>
        <p class="mt-1.5 text-[11px] text-zinc-500">Encrypted at rest</p>
      </div>
      <button type="button" onclick="switchTab('reports')" class="text-left p-4 rounded-xl bg-surface-panel border border-surface-border hover:border-surface-borderStrong transition">
        <p class="text-[11px] font-medium text-zinc-400">Open Reports</p>
        <p class="text-2xl font-semibold mt-1.5 tabular-nums {'text-amber-400' if pending_reports else 'text-white'}" id="stat-reports">{pending_reports}</p>
        <p class="mt-1.5 text-[11px] text-zinc-500 tabular-nums" id="stat-reports-total">{total_reports} total logged</p>
      </button>
    </section>

    <!-- TAB 1: USERS -->
    <section id="tab-users" class="space-y-4">
      <div class="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3">
        <div class="relative flex-1 max-w-md">
          <svg class="w-4 h-4 text-zinc-500 absolute left-3 top-2.5 pointer-events-none" fill="none" stroke="currentColor" stroke-width="1.8" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M21 21l-5.2-5.2M17 10a7 7 0 11-14 0 7 7 0 0114 0z"/></svg>
          <input
            type="search"
            id="user-search-input"
            placeholder="Search name, email, username, or ID..."
            oninput="handleSearch()"
            class="w-full pl-9 pr-3 py-2 rounded-lg bg-surface-panel border border-surface-border text-xs text-white placeholder-zinc-500 focus:outline-none focus:border-zinc-500 transition"
          >
        </div>

        <div class="flex items-center gap-2 overflow-x-auto pb-1 sm:pb-0">
          <select id="filter-provider" onchange="loadUsers()" aria-label="Filter by auth provider" class="px-3 py-2 rounded-lg bg-surface-panel border border-surface-border text-xs text-zinc-300 focus:outline-none focus:border-zinc-500">
            <option value="all">All Providers</option>
            <option value="google">Google</option>
            <option value="local">Email / Local</option>
          </select>
          <select id="filter-active" onchange="loadUsers()" aria-label="Filter by account status" class="px-3 py-2 rounded-lg bg-surface-panel border border-surface-border text-xs text-zinc-300 focus:outline-none focus:border-zinc-500">
            <option value="all">All Statuses</option>
            <option value="true">Active</option>
            <option value="false">Disabled</option>
          </select>
          <button type="button" onclick="loadUsers()" class="px-3 py-2 rounded-lg border border-surface-border bg-surface-panel hover:bg-surface-hover transition text-xs font-medium text-zinc-300">
            Refresh
          </button>
          <button type="button" onclick="openCreateUserModal()" class="px-3.5 py-2 rounded-lg bg-white hover:bg-zinc-200 transition text-xs font-semibold text-zinc-950 whitespace-nowrap">
            New User
          </button>
        </div>
      </div>

      <div class="overflow-x-auto rounded-xl border border-surface-border bg-surface-panel">
        <table class="w-full text-left text-xs text-zinc-300">
          <thead class="bg-surface-subtle text-[11px] font-medium text-zinc-400 border-b border-surface-border">
            <tr>
              <th class="px-4 py-3">User</th>
              <th class="px-4 py-3">Username</th>
              <th class="px-4 py-3">Provider</th>
              <th class="px-4 py-3">Role</th>
              <th class="px-4 py-3">Status</th>
              <th class="px-4 py-3">Joined</th>
              <th class="px-4 py-3 text-right">Actions</th>
            </tr>
          </thead>
          <tbody id="users-table-body" class="divide-y divide-surface-border">
            <tr>
              <td colspan="7" class="px-4 py-10 text-center text-zinc-500">Loading users...</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- TAB 2: USAGE & RETENTION ANALYTICS -->
    <section id="tab-analytics" class="hidden space-y-4">
      <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h2 class="text-sm font-semibold text-white">Usage &amp; retention analytics</h2>
          <p class="text-xs text-zinc-400 mt-0.5">Track top personas, repeat active days, and returning users from real chat activity.</p>
        </div>
        <div class="flex flex-wrap items-center gap-2 shrink-0">
          <div class="inline-flex items-center p-0.5 rounded-lg bg-surface-panel border border-surface-border text-[11px]" role="tablist" aria-label="Analytics range">
            <button type="button" data-analytics-range="24h" onclick="setAnalyticsRange('24h')" class="analytics-range-btn px-2.5 py-1 rounded-md font-medium text-zinc-400 hover:text-zinc-200 transition">24h</button>
            <button type="button" data-analytics-range="7d" onclick="setAnalyticsRange('7d')" class="analytics-range-btn px-2.5 py-1 rounded-md font-medium bg-zinc-800 text-white transition">7d</button>
            <button type="button" data-analytics-range="30d" onclick="setAnalyticsRange('30d')" class="analytics-range-btn px-2.5 py-1 rounded-md font-medium text-zinc-400 hover:text-zinc-200 transition">30d</button>
            <button type="button" data-analytics-range="all" onclick="setAnalyticsRange('all')" class="analytics-range-btn px-2.5 py-1 rounded-md font-medium text-zinc-400 hover:text-zinc-200 transition">All</button>
          </div>
          <span id="analytics-sync-status" class="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-surface-border bg-surface-panel text-[11px] text-zinc-400 tabular-nums">
            <span id="analytics-sync-dot" class="w-1.5 h-1.5 rounded-full bg-zinc-500"></span>
            <span id="analytics-sync-text">Not synced yet</span>
          </span>
          <button type="button" id="analytics-refresh-btn" onclick="loadAnalytics(true)" class="shrink-0 inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-surface-border bg-surface-panel hover:bg-surface-hover disabled:opacity-50 disabled:cursor-not-allowed text-xs font-medium text-zinc-300 transition">
            <svg id="analytics-refresh-icon" class="w-3.5 h-3.5" fill="none" stroke="currentColor" stroke-width="1.8" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M4 4v5h5M20 20v-5h-5M5.6 18.4A9 9 0 0019.9 13M18.4 5.6A9 9 0 004.1 11"/></svg>
            <span id="analytics-refresh-label">Refresh</span>
          </button>
        </div>
      </div>

      <div id="analytics-error-banner" class="hidden px-3.5 py-2.5 rounded-lg border border-rose-500/30 bg-rose-950/50 text-xs text-rose-200 flex items-center justify-between gap-3" role="alert">
        <span id="analytics-error-text">Unable to refresh analytics.</span>
        <button type="button" onclick="loadAnalytics(true)" class="shrink-0 px-2.5 py-1 rounded border border-rose-500/40 hover:bg-rose-900/50 text-[11px] font-medium text-rose-100">Retry</button>
      </div>

      <div class="grid grid-cols-2 lg:grid-cols-5 gap-3">
        <div class="p-4 rounded-xl bg-surface-panel border border-surface-border">
          <p class="text-[11px] font-medium text-zinc-400" id="an-active-label">Active Users · 7d</p>
          <p id="an-active" class="text-2xl font-semibold mt-1.5 text-white tabular-nums">—</p>
          <p id="an-active-breakdown" class="mt-1.5 text-[11px] text-zinc-500 tabular-nums">Waiting for data</p>
        </div>
        <div class="p-4 rounded-xl bg-surface-panel border border-surface-border">
          <p class="text-[11px] font-medium text-zinc-400" id="an-returning-label">Returning · 7d</p>
          <p id="an-returning" class="text-2xl font-semibold mt-1.5 text-emerald-400 tabular-nums">—</p>
          <p id="an-returning-breakdown" class="mt-1.5 text-[11px] text-zinc-500 tabular-nums">2+ active days or prior visit</p>
        </div>
        <div class="p-4 rounded-xl bg-surface-panel border border-surface-border">
          <p class="text-[11px] font-medium text-zinc-400">All-Time Returning</p>
          <p id="an-returning-all" class="text-2xl font-semibold mt-1.5 text-white tabular-nums">—</p>
          <p id="an-returning-all-breakdown" class="mt-1.5 text-[11px] text-zinc-500 tabular-nums">Users active on 2+ days</p>
        </div>
        <div class="p-4 rounded-xl bg-surface-panel border border-surface-border">
          <p class="text-[11px] font-medium text-zinc-400" id="an-messages-label">User Messages · 7d</p>
          <p id="an-messages" class="text-2xl font-semibold mt-1.5 text-white tabular-nums">—</p>
          <p id="an-messages-breakdown" class="mt-1.5 text-[11px] text-zinc-500 tabular-nums">Waiting for data</p>
        </div>
        <div class="p-4 rounded-xl bg-surface-panel border border-surface-border">
          <p class="text-[11px] font-medium text-zinc-400">Power Users (3+d)</p>
          <p id="an-power" class="text-2xl font-semibold mt-1.5 text-white tabular-nums">—</p>
          <p id="an-power-breakdown" class="mt-1.5 text-[11px] text-zinc-500 tabular-nums">Avg active days</p>
        </div>
      </div>

      <div class="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div class="lg:col-span-2 rounded-xl border border-surface-border bg-surface-panel p-4 flex flex-col">
          <div class="flex flex-wrap items-center justify-between gap-2 mb-3">
            <div>
              <h3 class="text-xs font-semibold text-white">Daily active users · new vs. returning</h3>
              <p id="an-daily-subtitle" class="text-[11px] text-zinc-500 mt-0.5">Users returning on a day after their first chat</p>
            </div>
            <span id="an-tz-label" class="text-[10px] font-mono text-zinc-500">IST</span>
          </div>
          <div id="an-daily-chart" class="w-full min-h-[210px] flex items-center justify-center text-xs text-zinc-500">Waiting for analytics</div>
          <div id="an-daily-legend" class="mt-3 pt-2.5 border-t border-surface-border flex flex-wrap items-center justify-between gap-2 text-[11px] text-zinc-400">
            <div class="flex flex-wrap items-center gap-4">
              <span class="inline-flex items-center gap-1.5"><span class="w-2.5 h-2.5 rounded-sm bg-zinc-400"></span>New users</span>
              <span class="inline-flex items-center gap-1.5"><span class="w-2.5 h-2.5 rounded-sm bg-emerald-500"></span>Returning users</span>
            </div>
            <span id="an-daily-peak" class="tabular-nums text-zinc-500"></span>
          </div>
        </div>

        <div class="rounded-xl border border-surface-border bg-surface-panel p-4 flex flex-col space-y-4">
          <div>
            <h3 class="text-xs font-semibold text-white">Return rate cohorts</h3>
            <p class="text-[11px] text-zinc-500 mt-0.5">Came back on or after Day N</p>
          </div>
          <div id="an-retention-bars" class="space-y-3 text-xs text-zinc-400">Waiting for analytics</div>
          <div class="pt-3 border-t border-surface-border space-y-2">
            <h4 class="text-[11px] font-medium text-zinc-300">Active days per user</h4>
            <div id="an-day-dist" class="space-y-1.5 text-[11px] text-zinc-400">Waiting for analytics</div>
          </div>
        </div>
      </div>

      <div class="rounded-xl border border-surface-border bg-surface-panel p-4 space-y-4">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 class="text-xs font-semibold text-white">Most used personas</h3>
            <p class="text-[11px] text-zinc-500 mt-0.5">Share of top 6 personas · click any persona in the table to inspect its logs</p>
          </div>
          <div class="inline-flex items-center p-0.5 rounded-lg bg-surface-base border border-surface-border text-[11px]" role="tablist" aria-label="Persona ranking metric">
            <button type="button" data-persona-mode="user_messages" onclick="setPersonaChartMode('user_messages')" class="persona-mode-btn px-2.5 py-1 rounded-md font-medium bg-zinc-800 text-white transition">Messages</button>
            <button type="button" data-persona-mode="unique_users" onclick="setPersonaChartMode('unique_users')" class="persona-mode-btn px-2.5 py-1 rounded-md font-medium text-zinc-400 hover:text-zinc-200 transition">Users</button>
            <button type="button" data-persona-mode="llm_tokens" onclick="setPersonaChartMode('llm_tokens')" class="persona-mode-btn px-2.5 py-1 rounded-md font-medium text-zinc-400 hover:text-zinc-200 transition">Tokens</button>
          </div>
        </div>
        <div id="an-persona-chart" class="space-y-3 text-xs text-zinc-400">Waiting for analytics</div>
      </div>

      <div class="rounded-xl border border-surface-border bg-surface-panel p-4 space-y-3 overflow-x-auto">
        <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div>
            <h3 class="text-xs font-semibold text-white">Persona usage leaderboard</h3>
            <p class="text-[11px] text-zinc-500 mt-0.5">Messages, unique users, returning users (2+ days), and LLM usage per persona</p>
          </div>
          <input type="search" id="an-persona-search" oninput="renderAnalyticsPersonas()" placeholder="Filter personas..." class="w-full sm:w-56 px-3 py-1.5 rounded-lg bg-surface-base border border-surface-border text-xs text-white placeholder-zinc-500 focus:outline-none focus:border-zinc-500 transition">
        </div>
        <table class="w-full text-left text-xs text-zinc-300">
          <thead class="text-[11px] font-medium text-zinc-500 border-b border-surface-border">
            <tr>
              <th class="py-2 pr-2">#</th>
              <th class="py-2 px-2">Persona</th>
              <th class="py-2 px-2 text-right">Messages</th>
              <th class="py-2 px-2 text-right">Users</th>
              <th class="py-2 px-2 text-right">Returning</th>
              <th class="py-2 px-2 text-right">LLM Calls</th>
              <th class="py-2 px-2 text-right">Tokens</th>
              <th class="py-2 px-2 text-right">Avg ms</th>
              <th class="py-2 px-2 text-right">Likes</th>
              <th class="py-2 pl-2 text-right">Last Active</th>
            </tr>
          </thead>
          <tbody id="an-personas-tbody" class="divide-y divide-surface-border">
            <tr><td colspan="10" class="py-6 text-center text-zinc-500">Waiting for analytics</td></tr>
          </tbody>
        </table>
      </div>

      <div class="rounded-xl border border-surface-border bg-surface-panel p-4 space-y-3 overflow-x-auto">
        <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div>
            <h3 class="text-xs font-semibold text-white">Returning &amp; engaged users</h3>
            <p class="text-[11px] text-zinc-500 mt-0.5">Click any user to filter their LLM request logs</p>
          </div>
          <div class="flex items-center gap-2">
            <input type="search" id="an-user-search" oninput="renderAnalyticsUsers()" placeholder="Filter users..." class="w-full sm:w-48 px-3 py-1.5 rounded-lg bg-surface-base border border-surface-border text-xs text-white placeholder-zinc-500 focus:outline-none focus:border-zinc-500 transition">
            <select id="an-user-status-filter" onchange="renderAnalyticsUsers()" aria-label="Filter by return status" class="px-2.5 py-1.5 rounded-lg bg-surface-base border border-surface-border text-xs text-zinc-300 focus:outline-none focus:border-zinc-500">
              <option value="all">All Statuses</option>
              <option value="returning_any">Returning (2+d)</option>
              <option value="power">Power (3+d)</option>
              <option value="new">New (1d)</option>
              <option value="inactive">Inactive</option>
            </select>
          </div>
        </div>
        <table class="w-full text-left text-xs text-zinc-300">
          <thead class="text-[11px] font-medium text-zinc-500 border-b border-surface-border">
            <tr>
              <th class="py-2 pr-3">User</th>
              <th class="py-2 px-2">Status</th>
              <th class="py-2 px-2 text-right">Active Days</th>
              <th class="py-2 px-2 text-right">Messages</th>
              <th class="py-2 px-2 text-right">Personas</th>
              <th class="py-2 px-2">Favorite Persona</th>
              <th class="py-2 pl-2 text-right">Last Active</th>
            </tr>
          </thead>
          <tbody id="an-users-tbody" class="divide-y divide-surface-border">
            <tr><td colspan="7" class="py-6 text-center text-zinc-500">Waiting for analytics</td></tr>
          </tbody>
        </table>
      </div>
    </section>

    <!-- TAB 3: MODERATION REPORTS -->
    <section id="tab-reports" class="hidden space-y-4">
      <div class="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3">
        <div class="relative flex-1 max-w-md">
          <svg class="w-4 h-4 text-zinc-500 absolute left-3 top-2.5 pointer-events-none" fill="none" stroke="currentColor" stroke-width="1.8" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M21 21l-5.2-5.2M17 10a7 7 0 11-14 0 7 7 0 0114 0z"/></svg>
          <input
            type="search"
            id="report-search-input"
            placeholder="Search companion, reporter email, reason..."
            oninput="handleReportSearch()"
            class="w-full pl-9 pr-3 py-2 rounded-lg bg-surface-panel border border-surface-border text-xs text-white placeholder-zinc-500 focus:outline-none focus:border-zinc-500 transition"
          >
        </div>

        <div class="flex items-center gap-2 overflow-x-auto pb-1 sm:pb-0">
          <select id="filter-report-status" onchange="loadReports()" aria-label="Filter by report status" class="px-3 py-2 rounded-lg bg-surface-panel border border-surface-border text-xs text-zinc-300 focus:outline-none focus:border-zinc-500">
            <option value="all">All Statuses</option>
            <option value="pending" selected>Pending Review</option>
            <option value="reviewed">Reviewed</option>
            <option value="actioned">Actioned</option>
            <option value="dismissed">Dismissed</option>
          </select>
          <select id="filter-report-type" onchange="loadReports()" aria-label="Filter by report type" class="px-3 py-2 rounded-lg bg-surface-panel border border-surface-border text-xs text-zinc-300 focus:outline-none focus:border-zinc-500">
            <option value="all">All Types</option>
            <option value="message">Messages</option>
            <option value="persona">Personas</option>
          </select>
          <button type="button" onclick="loadReports()" class="px-3 py-2 rounded-lg border border-surface-border bg-surface-panel hover:bg-surface-hover transition text-xs font-medium text-zinc-300">
            Refresh
          </button>
        </div>
      </div>

      <div class="rounded-xl border border-surface-border bg-surface-panel overflow-hidden">
        <div class="overflow-x-auto">
          <table class="w-full text-left text-xs text-zinc-300">
            <thead class="bg-surface-subtle text-[11px] font-medium text-zinc-400 border-b border-surface-border">
              <tr>
                <th class="py-3 px-4">Case</th>
                <th class="py-3 px-4">Status</th>
                <th class="py-3 px-4">Target</th>
                <th class="py-3 px-4">Reason</th>
                <th class="py-3 px-4">Content / Notes</th>
                <th class="py-3 px-4">Reporter</th>
                <th class="py-3 px-4 text-right">Actions</th>
              </tr>
            </thead>
            <tbody id="reports-table-body" class="divide-y divide-surface-border">
              <tr><td colspan="7" class="py-10 text-center text-zinc-500">Loading reports...</td></tr>
            </tbody>
          </table>
        </div>
      </div>
    </section>

    <!-- TAB 3: LLM TELEMETRY -->
    <section id="tab-llm" class="hidden space-y-4">
      <div class="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h2 class="text-sm font-semibold text-white">LLM usage &amp; provider quota</h2>
          <p class="text-xs text-zinc-400 mt-0.5">Live request, token, user, and persona attribution metrics plus latest Groq rate-limit headers. Prompts and message contents are never logged.</p>
        </div>
        <div class="flex items-center gap-2 shrink-0">
          <span id="llm-sync-status" class="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-surface-border bg-surface-panel text-[11px] text-zinc-400 tabular-nums">
            <span id="llm-sync-dot" class="w-1.5 h-1.5 rounded-full bg-zinc-500"></span>
            <span id="llm-sync-text">Not synced yet</span>
          </span>
          <button type="button" id="llm-refresh-btn" onclick="loadLLMUsage(true)" class="shrink-0 inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-surface-border bg-surface-panel hover:bg-surface-hover disabled:opacity-50 disabled:cursor-not-allowed text-xs font-medium text-zinc-300 transition">
            <svg id="llm-refresh-icon" class="w-3.5 h-3.5" fill="none" stroke="currentColor" stroke-width="1.8" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M4 4v5h5M20 20v-5h-5M5.6 18.4A9 9 0 0019.9 13M18.4 5.6A9 9 0 004.1 11"/></svg>
            <span id="llm-refresh-label">Refresh</span>
          </button>
        </div>
      </div>

      <div id="llm-error-banner" class="hidden px-3.5 py-2.5 rounded-lg border border-rose-500/30 bg-rose-950/50 text-xs text-rose-200 flex items-center justify-between gap-3" role="alert">
        <span id="llm-error-text">Unable to refresh LLM telemetry.</span>
        <button type="button" onclick="loadLLMUsage(true)" class="shrink-0 px-2.5 py-1 rounded border border-rose-500/40 hover:bg-rose-900/50 text-[11px] font-medium text-rose-100">Retry</button>
      </div>

      <div class="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <div class="p-4 rounded-xl bg-surface-panel border border-surface-border">
          <p class="text-[11px] font-medium text-zinc-400">Requests · 24h</p>
          <p id="llm-requests" class="text-2xl font-semibold mt-1.5 text-white tabular-nums">—</p>
          <p id="llm-request-breakdown" class="mt-1.5 text-[11px] text-zinc-500">Waiting for telemetry</p>
        </div>
        <div class="p-4 rounded-xl bg-surface-panel border border-surface-border">
          <p class="text-[11px] font-medium text-zinc-400">Tokens · 24h</p>
          <p id="llm-tokens" class="text-2xl font-semibold mt-1.5 text-white tabular-nums">—</p>
          <p id="llm-token-breakdown" class="mt-1.5 text-[11px] text-zinc-500">Input + output</p>
        </div>
        <div class="p-4 rounded-xl bg-surface-panel border border-surface-border">
          <p class="text-[11px] font-medium text-zinc-400">Success Rate · 24h</p>
          <p id="llm-success-rate" class="text-2xl font-semibold mt-1.5 text-emerald-400 tabular-nums">—</p>
          <p class="mt-1.5 text-[11px] text-zinc-500">Provider responses</p>
        </div>
        <div class="p-4 rounded-xl bg-surface-panel border border-surface-border">
          <p class="text-[11px] font-medium text-zinc-400">Avg Latency · 24h</p>
          <p id="llm-latency" class="text-2xl font-semibold mt-1.5 text-white tabular-nums">—</p>
          <p class="mt-1.5 text-[11px] text-zinc-500">Observed attempts</p>
        </div>
      </div>

      <div class="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div class="lg:col-span-2 rounded-xl border border-surface-border bg-surface-panel p-4 flex flex-col">
          <div class="flex flex-wrap items-center justify-between gap-2 mb-3">
            <div>
              <h3 class="text-xs font-semibold text-white">24-hour activity</h3>
              <p id="llm-hourly-subtitle" class="text-[11px] text-zinc-500 mt-0.5">Requests per hour · stacked by outcome</p>
            </div>
            <div class="inline-flex items-center p-0.5 rounded-lg bg-surface-base border border-surface-border text-[11px]" role="tablist" aria-label="Activity metric">
              <button type="button" data-chart-mode="requests" onclick="setHourlyChartMode('requests')" class="chart-mode-btn px-2.5 py-1 rounded-md font-medium bg-zinc-800 text-white transition">Requests</button>
              <button type="button" data-chart-mode="tokens" onclick="setHourlyChartMode('tokens')" class="chart-mode-btn px-2.5 py-1 rounded-md font-medium text-zinc-400 hover:text-zinc-200 transition">Tokens</button>
              <button type="button" data-chart-mode="latency" onclick="setHourlyChartMode('latency')" class="chart-mode-btn px-2.5 py-1 rounded-md font-medium text-zinc-400 hover:text-zinc-200 transition">Latency</button>
            </div>
          </div>
          <div id="llm-hourly-chart" class="w-full min-h-[210px] flex items-center justify-center text-xs text-zinc-500">Waiting for telemetry</div>
          <div id="llm-hourly-legend" class="mt-3 pt-2.5 border-t border-surface-border flex flex-wrap items-center justify-between gap-2 text-[11px] text-zinc-400"></div>
        </div>

        <div class="rounded-xl border border-surface-border bg-surface-panel p-4 flex flex-col">
          <div class="mb-3">
            <h3 class="text-xs font-semibold text-white">Outcome mix · 24h</h3>
            <p class="text-[11px] text-zinc-500 mt-0.5">Share of provider attempts</p>
          </div>
          <div id="llm-outcome-chart" class="flex-1 flex flex-col items-center justify-center text-xs text-zinc-500">Waiting for telemetry</div>
        </div>
      </div>

      <div class="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div class="rounded-xl border border-surface-border bg-surface-panel p-4">
          <div class="flex items-center justify-between gap-2 mb-3">
            <div>
              <h3 class="text-xs font-semibold text-white">Daily token volume · 7 days</h3>
              <p class="text-[11px] text-zinc-500 mt-0.5">Input vs. output tokens</p>
            </div>
            <span id="llm-tz-label" class="text-[10px] font-mono text-zinc-500">IST</span>
          </div>
          <div id="llm-daily-chart" class="w-full min-h-[190px] flex items-center justify-center text-xs text-zinc-500">Waiting for telemetry</div>
          <div class="mt-3 pt-2.5 border-t border-surface-border flex flex-wrap items-center gap-4 text-[11px] text-zinc-400">
            <span class="inline-flex items-center gap-1.5"><span class="w-2.5 h-2.5 rounded-sm bg-zinc-400"></span>Input tokens</span>
            <span class="inline-flex items-center gap-1.5"><span class="w-2.5 h-2.5 rounded-sm bg-emerald-400"></span>Output tokens</span>
          </div>
        </div>
        <div class="rounded-xl border border-surface-border bg-surface-panel p-4">
          <div class="mb-3">
            <h3 class="text-xs font-semibold text-white">Token share by model · 7 days</h3>
            <p class="text-[11px] text-zinc-500 mt-0.5">Relative load across Groq &amp; Bedrock</p>
          </div>
          <div id="llm-model-chart" class="space-y-3 text-xs text-zinc-400">Waiting for telemetry</div>
        </div>
      </div>

      <div class="rounded-xl border border-surface-border bg-surface-panel p-4 space-y-3">
        <div>
          <h3 class="text-xs font-semibold text-white">Groq quota snapshot</h3>
          <p class="text-[11px] text-zinc-500 mt-0.5">Reported per model from provider response headers.</p>
        </div>
        <div id="llm-quota-cards" class="grid grid-cols-1 md:grid-cols-2 gap-3">
          <p class="text-xs text-zinc-500">Waiting for telemetry</p>
        </div>
      </div>

      <div class="rounded-xl border border-surface-border bg-surface-panel p-4 overflow-x-auto">
        <h3 class="text-xs font-semibold text-white mb-3">Usage by model · 7 days</h3>
        <table class="w-full text-left text-xs text-zinc-300">
          <thead class="text-[11px] font-medium text-zinc-500 border-b border-surface-border">
            <tr><th class="py-2 pr-3">Provider / Model</th><th class="py-2 px-2 text-right">Requests</th><th class="py-2 px-2 text-right">Health (ok / 429 / err)</th><th class="py-2 px-2 text-right">Tokens</th><th class="py-2 pl-2 text-right">Avg ms</th></tr>
          </thead>
          <tbody id="llm-model-usage" class="divide-y divide-surface-border">
            <tr><td colspan="5" class="py-4 text-center text-zinc-500">Waiting for telemetry</td></tr>
          </tbody>
        </table>
      </div>

      <div class="rounded-xl border border-surface-border bg-surface-panel p-4 space-y-3 overflow-x-auto">
        <div class="flex flex-col lg:flex-row lg:items-center justify-between gap-2.5">
          <div class="flex items-center gap-2.5 min-w-0">
            <h3 class="text-xs font-semibold text-white">Recent attempts</h3>
            <span id="llm-recent-meta" class="text-[10px] text-zinc-500 tabular-nums">Waiting for telemetry</span>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <input
              type="search"
              id="llm-search-input"
              placeholder="Filter user, email, persona, model..."
              oninput="handleLLMSearch()"
              onkeydown="if (event.key === 'Enter') loadLLMUsage(true)"
              class="w-full sm:w-56 px-2.5 py-1.5 rounded-lg bg-surface-base border border-surface-border text-xs text-white placeholder-zinc-500 focus:outline-none focus:border-zinc-500 transition"
            >
            <select id="llm-window-select" onchange="loadLLMUsage(false)" aria-label="Recent attempts window" class="px-2.5 py-1.5 rounded-lg bg-surface-base border border-surface-border text-xs text-zinc-300 focus:outline-none focus:border-zinc-500">
              <option value="24h" selected>24h</option>
              <option value="7d">7 days</option>
              <option value="30d">30 days</option>
              <option value="all">All time</option>
            </select>
            <select id="llm-limit-select" onchange="loadLLMUsage(false)" aria-label="Recent attempts limit" class="px-2.5 py-1.5 rounded-lg bg-surface-base border border-surface-border text-xs text-zinc-300 focus:outline-none focus:border-zinc-500">
              <option value="30">30 rows</option>
              <option value="50" selected>50 rows</option>
              <option value="100">100 rows</option>
              <option value="200">200 rows</option>
            </select>
            <button type="button" id="llm-clear-search-btn" onclick="clearLLMSearch()" class="hidden px-2.5 py-1.5 rounded-lg border border-surface-border bg-surface-subtle hover:bg-surface-hover text-[11px] font-medium text-zinc-300">Clear</button>
            <span class="text-[10px] text-zinc-500 whitespace-nowrap">Manual refresh only</span>
          </div>
        </div>
        <table class="w-full text-left text-xs text-zinc-300">
          <thead class="text-[11px] font-medium text-zinc-500 border-b border-surface-border">
            <tr>
              <th class="py-2 pr-3">Time</th>
              <th class="py-2 px-2">User</th>
              <th class="py-2 px-2">Persona</th>
              <th class="py-2 px-2">Provider / Model</th>
              <th class="py-2 px-2">Purpose</th>
              <th class="py-2 px-2">Status</th>
              <th class="py-2 px-2 text-right">Tokens</th>
              <th class="py-2 px-2 text-right">Latency</th>
              <th class="py-2 pl-2">Details</th>
            </tr>
          </thead>
          <tbody id="llm-recent-usage" class="divide-y divide-surface-border">
            <tr><td colspan="9" class="py-4 text-center text-zinc-500">Waiting for telemetry</td></tr>
          </tbody>
        </table>
      </div>
    </section>

  </main>

  <!-- CREATE USER MODAL -->
  <div id="create-user-modal" class="fixed inset-0 bg-black/75 backdrop-blur-sm z-50 hidden flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-labelledby="create-modal-title">
    <div class="bg-surface-panel border border-surface-borderStrong rounded-xl w-full max-w-lg p-6 space-y-4 shadow-2xl">
      <div class="flex items-center justify-between border-b border-surface-border pb-3">
        <h3 id="create-modal-title" class="text-sm font-semibold text-white">Create User Account</h3>
        <button type="button" onclick="closeCreateUserModal()" aria-label="Close" class="text-zinc-500 hover:text-white transition p-1">
          <svg class="w-4 h-4" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M6 18L18 6M6 6l12 12"/></svg>
        </button>
      </div>

      <form id="create-user-form" onsubmit="submitCreateUser(event)" class="space-y-3.5">
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label class="block text-[11px] font-medium text-zinc-400 mb-1">Email</label>
            <input type="email" id="create-email" required class="w-full px-3 py-2 rounded-lg bg-surface-base border border-surface-border text-xs text-white focus:outline-none focus:border-zinc-500">
          </div>
          <div>
            <label class="block text-[11px] font-medium text-zinc-400 mb-1">Password</label>
            <input type="password" id="create-password" minlength="6" placeholder="Min 6 characters" class="w-full px-3 py-2 rounded-lg bg-surface-base border border-surface-border text-xs text-white focus:outline-none focus:border-zinc-500">
          </div>
        </div>
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label class="block text-[11px] font-medium text-zinc-400 mb-1">Display Name</label>
            <input type="text" id="create-name" class="w-full px-3 py-2 rounded-lg bg-surface-base border border-surface-border text-xs text-white focus:outline-none focus:border-zinc-500">
          </div>
          <div>
            <label class="block text-[11px] font-medium text-zinc-400 mb-1">Username</label>
            <input type="text" id="create-username" class="w-full px-3 py-2 rounded-lg bg-surface-base border border-surface-border text-xs text-white focus:outline-none focus:border-zinc-500">
          </div>
        </div>
        <div class="pt-2 border-t border-surface-border grid grid-cols-2 gap-2 text-xs text-zinc-300">
          <label class="flex items-center gap-2"><input type="checkbox" id="create-verified" checked class="rounded border-surface-border bg-surface-base"><span>Verified email</span></label>
          <label class="flex items-center gap-2"><input type="checkbox" id="create-staff" class="rounded border-surface-border bg-surface-base"><span>Staff access</span></label>
        </div>
        <div class="flex items-center justify-end gap-2 pt-3 border-t border-surface-border">
          <button type="button" onclick="closeCreateUserModal()" class="px-3.5 py-2 rounded-lg border border-surface-border bg-surface-subtle text-zinc-300 hover:bg-surface-hover text-xs font-medium">Cancel</button>
          <button type="submit" class="px-4 py-2 rounded-lg bg-white text-zinc-950 hover:bg-zinc-200 text-xs font-semibold">Create User</button>
        </div>
      </form>
    </div>
  </div>

  <!-- EDIT USER MODAL -->
  <div id="edit-user-modal" class="fixed inset-0 bg-black/75 backdrop-blur-sm z-50 hidden flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-labelledby="edit-modal-title">
    <div class="bg-surface-panel border border-surface-borderStrong rounded-xl w-full max-w-lg p-6 space-y-4 shadow-2xl">
      <div class="flex items-center justify-between border-b border-surface-border pb-3">
        <h3 id="edit-modal-title" class="text-sm font-semibold text-white">Edit User Account</h3>
        <button type="button" onclick="closeEditModal()" aria-label="Close" class="text-zinc-500 hover:text-white transition p-1">
          <svg class="w-4 h-4" fill="none" stroke="currentColor" stroke-width="2" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" d="M6 18L18 6M6 6l12 12"/></svg>
        </button>
      </div>

      <form id="edit-user-form" onsubmit="saveUserEdit(event)" class="space-y-3.5">
        <input type="hidden" id="edit-user-id">
        <div>
          <label class="block text-[11px] font-medium text-zinc-400 mb-1">Email</label>
          <input type="email" id="edit-email" required class="w-full px-3 py-2 rounded-lg bg-surface-base border border-surface-border text-xs text-white focus:outline-none focus:border-zinc-500">
        </div>
        <div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <div>
            <label class="block text-[11px] font-medium text-zinc-400 mb-1">Display Name</label>
            <input type="text" id="edit-name" class="w-full px-3 py-2 rounded-lg bg-surface-base border border-surface-border text-xs text-white focus:outline-none focus:border-zinc-500">
          </div>
          <div>
            <label class="block text-[11px] font-medium text-zinc-400 mb-1">Username</label>
            <input type="text" id="edit-username" class="w-full px-3 py-2 rounded-lg bg-surface-base border border-surface-border text-xs text-white focus:outline-none focus:border-zinc-500">
          </div>
        </div>
        <div>
          <label class="block text-[11px] font-medium text-zinc-400 mb-1">Avatar URL</label>
          <input type="text" id="edit-picture" class="w-full px-3 py-2 rounded-lg bg-surface-base border border-surface-border text-xs text-white focus:outline-none focus:border-zinc-500">
        </div>

        <div class="pt-2 border-t border-surface-border grid grid-cols-2 gap-2.5 text-xs text-zinc-300">
          <label class="flex items-center gap-2"><input type="checkbox" id="edit-is-active" class="rounded border-surface-border bg-surface-base"><span>Active account</span></label>
          <label class="flex items-center gap-2"><input type="checkbox" id="edit-verified-email" class="rounded border-surface-border bg-surface-base"><span>Verified email</span></label>
          <label class="flex items-center gap-2"><input type="checkbox" id="edit-is-staff" class="rounded border-surface-border bg-surface-base"><span>Staff access</span></label>
          <label class="flex items-center gap-2"><input type="checkbox" id="edit-is-superuser" class="rounded border-surface-border bg-surface-base"><span>Superuser</span></label>
        </div>

        <div class="flex items-center justify-end gap-2 pt-3 border-t border-surface-border">
          <button type="button" onclick="closeEditModal()" class="px-3.5 py-2 rounded-lg border border-surface-border bg-surface-subtle text-zinc-300 hover:bg-surface-hover text-xs font-medium">Cancel</button>
          <button type="submit" class="px-4 py-2 rounded-lg bg-white text-zinc-950 hover:bg-zinc-200 text-xs font-semibold">Save Changes</button>
        </div>
      </form>
    </div>
  </div>

  <!-- CONFIRM ACTION MODAL -->
  <div id="confirm-modal" class="fixed inset-0 bg-black/75 backdrop-blur-sm z-50 hidden flex items-center justify-center p-4" role="alertdialog" aria-modal="true" aria-labelledby="confirm-title">
    <div class="bg-surface-panel border border-surface-borderStrong rounded-xl w-full max-w-sm p-5 space-y-4 shadow-2xl">
      <div>
        <h3 id="confirm-title" class="text-sm font-semibold text-white">Confirm action</h3>
        <p id="confirm-message" class="text-xs text-zinc-400 mt-1.5 leading-relaxed"></p>
      </div>
      <div class="flex items-center justify-end gap-2 pt-2 border-t border-surface-border">
        <button type="button" onclick="closeConfirmModal()" class="px-3.5 py-1.5 rounded-lg border border-surface-border bg-surface-subtle text-zinc-300 hover:bg-surface-hover text-xs font-medium">Cancel</button>
        <button type="button" id="confirm-ok-btn" class="px-3.5 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-500 text-white text-xs font-semibold">Delete</button>
      </div>
    </div>
  </div>

  <!-- CHART TOOLTIP -->
  <div id="chart-tooltip" class="fixed z-50 hidden pointer-events-none px-2.5 py-2 rounded-lg border border-surface-borderStrong bg-zinc-950/95 shadow-2xl text-[11px] text-zinc-200 leading-relaxed tabular-nums"></div>

  <!-- TOAST -->
  <div id="toast" class="fixed bottom-5 right-5 z-50 hidden px-4 py-2.5 rounded-lg border text-xs font-medium shadow-xl"></div>

  <script>
    let currentUsers = [];
    let currentReports = [];
    let activeTab = 'users';
    const loadedTabs = {{ users: false, analytics: false, reports: false, llm: false }};
    let llmRequestSeq = 0;
    let llmSearchTimeout = null;
    let lastLLMData = null;
    let analyticsRequestSeq = 0;
    let analyticsRange = '7d';
    let personaChartMode = 'user_messages';
    let lastAnalyticsData = null;
    let hourlyChartMode = 'requests';
    let searchTimeout = null;
    let reportSearchTimeout = null;
    let pendingConfirmAction = null;
    let toastTimer = null;
    const consoleCsrfToken = "{csrf_token}";

    function escapeHtml(value) {{
      return String(value ?? '').replace(/[&<>"']/g, char => ({{
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
      }}[char]));
    }}

    function safeImageUrl(url) {{
      const s = String(url || '').trim();
      if (/^https?:\\/\\//i.test(s) || /^data:image\\//i.test(s)) return s;
      return '';
    }}

    function formatNumber(value) {{
      return Number(value || 0).toLocaleString();
    }}

    function formatCompact(value) {{
      const n = Number(value || 0);
      if (n >= 1000000) return `${{(n / 1000000).toFixed(n >= 10000000 ? 0 : 1)}}M`;
      if (n >= 1000) return `${{(n / 1000).toFixed(n >= 10000 ? 0 : 1)}}k`;
      return String(Math.round(n));
    }}

    function showChartTooltip(evt, rawTip) {{
      const tip = document.getElementById('chart-tooltip');
      if (!tip || !rawTip) return;
      let spec = null;
      try {{ spec = JSON.parse(rawTip); }} catch {{ return; }}
      tip.replaceChildren();
      if (spec.title) {{
        const title = document.createElement('div');
        title.className = 'font-semibold text-white mb-0.5';
        title.textContent = spec.title;
        tip.appendChild(title);
      }}
      (spec.rows || []).forEach(row => {{
        const line = document.createElement('div');
        if (row.cls) line.className = row.cls;
        line.textContent = row.text;
        tip.appendChild(line);
      }});
      tip.classList.remove('hidden');
      const pad = 12;
      const tipRect = tip.getBoundingClientRect();
      let x = evt.clientX + pad;
      let y = evt.clientY - tipRect.height - pad;
      if (x + tipRect.width > window.innerWidth - 8) x = evt.clientX - tipRect.width - pad;
      if (y < 8) y = evt.clientY + pad;
      tip.style.left = `${{Math.max(8, x)}}px`;
      tip.style.top = `${{Math.max(8, y)}}px`;
    }}

    function encodeTip(title, rows) {{
      return escapeHtml(JSON.stringify({{ title, rows }}));
    }}

    function hideChartTooltip() {{
      const tip = document.getElementById('chart-tooltip');
      if (tip) tip.classList.add('hidden');
    }}

    function bindChartHover(container) {{
      if (!container) return;
      container.querySelectorAll('[data-tip]').forEach(el => {{
        el.addEventListener('pointerenter', (e) => showChartTooltip(e, el.dataset.tip));
        el.addEventListener('pointermove', (e) => showChartTooltip(e, el.dataset.tip));
        el.addEventListener('pointerleave', hideChartTooltip);
      }});
    }}

    function setHourlyChartMode(mode) {{
      if (!['requests', 'tokens', 'latency'].includes(mode)) return;
      hourlyChartMode = mode;
      document.querySelectorAll('.chart-mode-btn').forEach(btn => {{
        const active = btn.dataset.chartMode === mode;
        btn.className = active
          ? 'chart-mode-btn px-2.5 py-1 rounded-md font-medium bg-zinc-800 text-white transition'
          : 'chart-mode-btn px-2.5 py-1 rounded-md font-medium text-zinc-400 hover:text-zinc-200 transition';
      }});
      const subtitle = document.getElementById('llm-hourly-subtitle');
      if (subtitle) {{
        subtitle.textContent = mode === 'requests'
          ? 'Requests per hour · stacked by outcome'
          : mode === 'tokens'
            ? 'Input vs. output tokens per hour'
            : 'Average provider latency per hour (ms)';
      }}
      if (lastLLMData) renderHourlyChart(lastLLMData.hourly || []);
    }}

    function renderHourlyChart(hourly) {{
      const host = document.getElementById('llm-hourly-chart');
      const legend = document.getElementById('llm-hourly-legend');
      if (!host || !legend) return;
      if (!hourly.length) {{
        host.innerHTML = '<p class="text-xs text-zinc-500">No hourly telemetry available yet.</p>';
        legend.innerHTML = '';
        return;
      }}

      const W = 720, H = 205;
      const ml = 44, mr = 14, mt = 14, mb = 28;
      const cw = W - ml - mr;
      const ch = H - mt - mb;
      const n = hourly.length;
      const step = cw / n;
      const barW = Math.max(6, Math.min(18, step * 0.62));

      let values = [];
      if (hourlyChartMode === 'requests') {{
        values = hourly.map(h => Number(h.requests || 0));
      }} else if (hourlyChartMode === 'tokens') {{
        values = hourly.map(h => Number(h.input_tokens || 0) + Number(h.output_tokens || 0));
      }} else {{
        values = hourly.map(h => Number(h.average_latency_ms || 0));
      }}
      const maxVal = Math.max(1, ...values);
      const ticks = [0, 0.5, 1];
      const gridLines = ticks.map(t => {{
        const y = mt + ch - ch * t;
        const lbl = hourlyChartMode === 'latency' ? `${{formatCompact(maxVal * t)}}ms` : formatCompact(maxVal * t);
        return `<line x1="${{ml}}" y1="${{y.toFixed(1)}}" x2="${{W - mr}}" y2="${{y.toFixed(1)}}" stroke="#24242a" stroke-dasharray="${{t === 0 ? '' : '3 3'}}"/>
                <text x="${{ml - 8}}" y="${{(y + 3.5).toFixed(1)}}" text-anchor="end" fill="#71717a" font-size="10" font-family="Inter, sans-serif">${{lbl}}</text>`;
      }}).join('');

      const xLabels = hourly.map((h, i) => {{
        if (i % 4 !== 0 && i !== n - 1) return '';
        const x = ml + step * i + step / 2;
        return `<text x="${{x.toFixed(1)}}" y="${{H - 8}}" text-anchor="middle" fill="#71717a" font-size="10" font-family="Inter, sans-serif">${{escapeHtml(h.label)}}</text>`;
      }}).join('');

      let seriesSvg = '';
      if (hourlyChartMode === 'requests') {{
        seriesSvg = hourly.map((h, i) => {{
          const cx = ml + step * i + step / 2;
          const bx = cx - barW / 2;
          const ok = Number(h.successes || 0);
          const rl = Number(h.rate_limited || 0);
          const fail = Number(h.failures || 0);
          const tot = Number(h.requests || 0);
          let curY = mt + ch;
          const segs = [];
          if (ok > 0) {{
            const sh = (ok / maxVal) * ch;
            curY -= sh;
            segs.push(`<rect x="${{bx.toFixed(1)}}" y="${{curY.toFixed(1)}}" width="${{barW.toFixed(1)}}" height="${{Math.max(1, sh).toFixed(1)}}" rx="1.5" fill="#10b981"/>`);
          }}
          if (rl > 0) {{
            const sh = (rl / maxVal) * ch;
            curY -= sh;
            segs.push(`<rect x="${{bx.toFixed(1)}}" y="${{curY.toFixed(1)}}" width="${{barW.toFixed(1)}}" height="${{Math.max(1, sh).toFixed(1)}}" rx="1.5" fill="#f59e0b"/>`);
          }}
          if (fail > 0) {{
            const sh = (fail / maxVal) * ch;
            curY -= sh;
            segs.push(`<rect x="${{bx.toFixed(1)}}" y="${{curY.toFixed(1)}}" width="${{barW.toFixed(1)}}" height="${{Math.max(1, sh).toFixed(1)}}" rx="1.5" fill="#f43f5e"/>`);
          }}
          if (tot === 0) {{
            segs.push(`<rect x="${{bx.toFixed(1)}}" y="${{(mt + ch - 2).toFixed(1)}}" width="${{barW.toFixed(1)}}" height="2" rx="1" fill="#27272a"/>`);
          }}
          const tip = encodeTip(h.label, [
            {{ text: `${{formatNumber(tot)}} total requests` }},
            {{ cls: 'text-emerald-400', text: `${{formatNumber(ok)}} success` }},
            {{ cls: 'text-amber-400', text: `${{formatNumber(rl)}} rate-limited` }},
            {{ cls: 'text-rose-400', text: `${{formatNumber(fail)}} failed` }},
          ]);
          return `<g class="cursor-default" data-tip="${{tip}}"><rect x="${{(ml + step * i).toFixed(1)}}" y="${{mt}}" width="${{step.toFixed(1)}}" height="${{ch}}" fill="transparent"/>${{segs.join('')}}</g>`;
        }}).join('');
        legend.innerHTML = `<div class="flex flex-wrap items-center gap-4">
          <span class="inline-flex items-center gap-1.5"><span class="w-2.5 h-2.5 rounded-sm bg-emerald-500"></span>Success</span>
          <span class="inline-flex items-center gap-1.5"><span class="w-2.5 h-2.5 rounded-sm bg-amber-500"></span>Rate limited</span>
          <span class="inline-flex items-center gap-1.5"><span class="w-2.5 h-2.5 rounded-sm bg-rose-500"></span>Failed</span>
        </div><span class="tabular-nums text-zinc-500">Peak: ${{formatNumber(Math.max(0, ...values))}} req/h</span>`;
      }} else if (hourlyChartMode === 'tokens') {{
        seriesSvg = hourly.map((h, i) => {{
          const cx = ml + step * i + step / 2;
          const bx = cx - barW / 2;
          const tin = Number(h.input_tokens || 0);
          const tout = Number(h.output_tokens || 0);
          const tot = tin + tout;
          let curY = mt + ch;
          const segs = [];
          if (tin > 0) {{
            const sh = (tin / maxVal) * ch;
            curY -= sh;
            segs.push(`<rect x="${{bx.toFixed(1)}}" y="${{curY.toFixed(1)}}" width="${{barW.toFixed(1)}}" height="${{Math.max(1, sh).toFixed(1)}}" rx="1.5" fill="#71717a"/>`);
          }}
          if (tout > 0) {{
            const sh = (tout / maxVal) * ch;
            curY -= sh;
            segs.push(`<rect x="${{bx.toFixed(1)}}" y="${{curY.toFixed(1)}}" width="${{barW.toFixed(1)}}" height="${{Math.max(1, sh).toFixed(1)}}" rx="1.5" fill="#34d399"/>`);
          }}
          if (tot === 0) {{
            segs.push(`<rect x="${{bx.toFixed(1)}}" y="${{(mt + ch - 2).toFixed(1)}}" width="${{barW.toFixed(1)}}" height="2" rx="1" fill="#27272a"/>`);
          }}
          const tip = encodeTip(h.label, [
            {{ text: `${{formatNumber(tot)}} total tokens` }},
            {{ cls: 'text-zinc-300', text: `${{formatNumber(tin)}} input` }},
            {{ cls: 'text-emerald-400', text: `${{formatNumber(tout)}} output` }},
          ]);
          return `<g class="cursor-default" data-tip="${{tip}}"><rect x="${{(ml + step * i).toFixed(1)}}" y="${{mt}}" width="${{step.toFixed(1)}}" height="${{ch}}" fill="transparent"/>${{segs.join('')}}</g>`;
        }}).join('');
        legend.innerHTML = `<div class="flex flex-wrap items-center gap-4">
          <span class="inline-flex items-center gap-1.5"><span class="w-2.5 h-2.5 rounded-sm bg-zinc-500"></span>Input tokens</span>
          <span class="inline-flex items-center gap-1.5"><span class="w-2.5 h-2.5 rounded-sm bg-emerald-400"></span>Output tokens</span>
        </div><span class="tabular-nums text-zinc-500">Peak: ${{formatNumber(Math.max(0, ...values))}} tok/h</span>`;
      }} else {{
        const activePts = hourly.map((h, i) => {{
          const ms = Number(h.average_latency_ms || 0);
          const x = ml + step * i + step / 2;
          const y = mt + ch - (ms / maxVal) * ch;
          return {{ x, y, ms, req: Number(h.requests || 0), label: h.label }};
        }});
        const linePath = activePts.filter(p => p.req > 0).map((p, idx) => `${{idx === 0 ? 'M' : 'L'}}${{p.x.toFixed(1)}},${{p.y.toFixed(1)}}`).join(' ');
        const areaPts = activePts.filter(p => p.req > 0);
        const areaPath = areaPts.length >= 2
          ? `${{linePath}} L${{areaPts[areaPts.length - 1].x.toFixed(1)}},${{(mt + ch).toFixed(1)}} L${{areaPts[0].x.toFixed(1)}},${{(mt + ch).toFixed(1)}} Z`
          : '';
        const dots = activePts.map(p => {{
          const tip = encodeTip(p.label, [
            {{ text: p.req > 0 ? `${{formatNumber(Math.round(p.ms))}} ms avg` : 'No requests' }},
            {{ cls: 'text-zinc-400', text: `${{formatNumber(p.req)}} req` }},
          ]);
          const dot = p.req > 0
            ? `<circle cx="${{p.x.toFixed(1)}}" cy="${{p.y.toFixed(1)}}" r="3" fill="#fafafa" stroke="#09090b" stroke-width="1.5"/>`
            : '';
          return `<g class="cursor-default" data-tip="${{tip}}"><rect x="${{(p.x - step / 2).toFixed(1)}}" y="${{mt}}" width="${{step.toFixed(1)}}" height="${{ch}}" fill="transparent"/>${{dot}}</g>`;
        }}).join('');
        seriesSvg = `${{areaPath ? `<path d="${{areaPath}}" fill="url(#latGrad)"/>` : ''}}
                     ${{linePath ? `<path d="${{linePath}}" fill="none" stroke="#e4e4e7" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/>` : ''}}
                     ${{dots}}`;
        const nonZero = activePts.filter(p => p.req > 0).map(p => p.ms);
        const peakMs = nonZero.length ? Math.round(Math.max(...nonZero)) : 0;
        legend.innerHTML = `<div class="flex items-center gap-2"><span class="w-3 h-0.5 rounded bg-zinc-200 inline-block"></span><span>Avg latency per active hour</span></div><span class="tabular-nums text-zinc-500">Peak: ${{formatNumber(peakMs)}} ms</span>`;
      }}

      host.innerHTML = `<svg viewBox="0 0 ${{W}} ${{H}}" class="w-full h-[210px] overflow-visible" role="img" aria-label="24-hour LLM telemetry chart">
        <defs>
          <linearGradient id="latGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="#ffffff" stop-opacity="0.16"/>
            <stop offset="100%" stop-color="#ffffff" stop-opacity="0"/>
          </linearGradient>
        </defs>
        ${{gridLines}}
        ${{xLabels}}
        ${{seriesSvg}}
      </svg>`;
      bindChartHover(host);
    }}

    function renderOutcomeChart(summary) {{
      const host = document.getElementById('llm-outcome-chart');
      if (!host) return;
      const ok = Number(summary.successes || 0);
      const rl = Number(summary.rate_limited || 0);
      const fail = Number(summary.failures || 0);
      const total = ok + rl + fail;
      const r = 52;
      const circ = 2 * Math.PI * r;
      const pctOk = total ? Math.round((ok / total) * 100) : 0;

      let offset = 0;
      const segs = [];
      [
        {{ label: 'Success', count: ok, color: '#10b981' }},
        {{ label: 'Rate limited', count: rl, color: '#f59e0b' }},
        {{ label: 'Failed', count: fail, color: '#f43f5e' }},
      ].forEach(item => {{
        if (item.count <= 0 || total <= 0) return;
        const len = (item.count / total) * circ;
        const tip = encodeTip(`${{item.label}}`, [
          {{ text: `${{formatNumber(item.count)}} requests (${{Math.round((item.count / total) * 100)}}%)` }},
        ]);
        segs.push(`<circle cx="70" cy="70" r="${{r}}" fill="none" stroke="${{item.color}}" stroke-width="14" stroke-dasharray="${{len.toFixed(2)}} ${{(circ - len).toFixed(2)}}" stroke-dashoffset="${{(-offset).toFixed(2)}}" transform="rotate(-90 70 70)" data-tip="${{tip}}" class="cursor-default"/>`);
        offset += len;
      }});

      const emptyRing = total === 0
        ? `<circle cx="70" cy="70" r="${{r}}" fill="none" stroke="#24242a" stroke-width="14"/>`
        : '';

      host.innerHTML = `<div class="flex flex-col items-center gap-4 w-full">
        <div class="relative w-[140px] h-[140px]">
          <svg viewBox="0 0 140 140" class="w-full h-full" role="img" aria-label="24-hour outcome breakdown">
            ${{emptyRing}}
            ${{segs.join('')}}
          </svg>
          <div class="absolute inset-0 flex flex-col items-center justify-center pointer-events-none">
            <span class="text-xl font-semibold text-white tabular-nums">${{total ? `${{pctOk}}%` : '—'}}</span>
            <span class="text-[10px] text-zinc-500">${{total ? 'success' : 'no data'}}</span>
          </div>
        </div>
        <div class="w-full space-y-1.5 text-[11px] tabular-nums">
          <div class="flex items-center justify-between"><span class="inline-flex items-center gap-2 text-zinc-300"><span class="w-2 h-2 rounded-full bg-emerald-500"></span>Success</span><span class="text-white font-medium">${{formatNumber(ok)}}</span></div>
          <div class="flex items-center justify-between"><span class="inline-flex items-center gap-2 text-zinc-300"><span class="w-2 h-2 rounded-full bg-amber-500"></span>Rate limited</span><span class="text-white font-medium">${{formatNumber(rl)}}</span></div>
          <div class="flex items-center justify-between"><span class="inline-flex items-center gap-2 text-zinc-300"><span class="w-2 h-2 rounded-full bg-rose-500"></span>Failed</span><span class="text-white font-medium">${{formatNumber(fail)}}</span></div>
        </div>
      </div>`;
      bindChartHover(host);
    }}

    function renderDailyChart(daily) {{
      const host = document.getElementById('llm-daily-chart');
      if (!host) return;
      if (!daily.length) {{
        host.innerHTML = '<p class="text-xs text-zinc-500">No recorded usage in the last 7 days.</p>';
        return;
      }}
      const W = 560, H = 190;
      const ml = 44, mr = 14, mt = 14, mb = 28;
      const cw = W - ml - mr;
      const ch = H - mt - mb;
      const maxVal = Math.max(1, ...daily.map(d => Number(d.input_tokens || 0) + Number(d.output_tokens || 0)));
      const step = cw / daily.length;
      const barW = Math.max(14, Math.min(34, step * 0.56));

      const grid = [0, 0.5, 1].map(t => {{
        const y = mt + ch - ch * t;
        return `<line x1="${{ml}}" y1="${{y.toFixed(1)}}" x2="${{W - mr}}" y2="${{y.toFixed(1)}}" stroke="#24242a" stroke-dasharray="${{t === 0 ? '' : '3 3'}}"/>
                <text x="${{ml - 8}}" y="${{(y + 3.5).toFixed(1)}}" text-anchor="end" fill="#71717a" font-size="10" font-family="Inter, sans-serif">${{formatCompact(maxVal * t)}}</text>`;
      }}).join('');

      const bars = daily.map((d, i) => {{
        const tin = Number(d.input_tokens || 0);
        const tout = Number(d.output_tokens || 0);
        const tot = tin + tout;
        const cx = ml + step * i + step / 2;
        const bx = cx - barW / 2;
        const parts = (d.day || '').split('-');
        const shortLbl = parts.length === 3 ? `${{parts[1]}}/${{parts[2]}}` : d.day;
        let curY = mt + ch;
        const segs = [];
        if (tin > 0) {{
          const sh = (tin / maxVal) * ch;
          curY -= sh;
          segs.push(`<rect x="${{bx.toFixed(1)}}" y="${{curY.toFixed(1)}}" width="${{barW.toFixed(1)}}" height="${{Math.max(1.5, sh).toFixed(1)}}" rx="2" fill="#a1a1aa"/>`);
        }}
        if (tout > 0) {{
          const sh = (tout / maxVal) * ch;
          curY -= sh;
          segs.push(`<rect x="${{bx.toFixed(1)}}" y="${{curY.toFixed(1)}}" width="${{barW.toFixed(1)}}" height="${{Math.max(1.5, sh).toFixed(1)}}" rx="2" fill="#34d399"/>`);
        }}
        if (tot === 0) {{
          segs.push(`<rect x="${{bx.toFixed(1)}}" y="${{(mt + ch - 2).toFixed(1)}}" width="${{barW.toFixed(1)}}" height="2" rx="1" fill="#27272a"/>`);
        }}
        const tip = encodeTip(d.day, [
          {{ text: `${{formatNumber(d.requests || 0)}} requests` }},
          {{ cls: 'text-zinc-300', text: `${{formatNumber(tin)}} input tokens` }},
          {{ cls: 'text-emerald-400', text: `${{formatNumber(tout)}} output tokens` }},
          {{ cls: 'text-zinc-400 pt-0.5 border-t border-zinc-800 mt-0.5', text: `Total: ${{formatNumber(tot)}}` }},
        ]);
        return `<g class="cursor-default" data-tip="${{tip}}">
          <rect x="${{(ml + step * i).toFixed(1)}}" y="${{mt}}" width="${{step.toFixed(1)}}" height="${{ch}}" fill="transparent"/>
          ${{segs.join('')}}
          <text x="${{cx.toFixed(1)}}" y="${{H - 8}}" text-anchor="middle" fill="#71717a" font-size="10" font-family="Inter, sans-serif">${{escapeHtml(shortLbl)}}</text>
        </g>`;
      }}).join('');

      host.innerHTML = `<svg viewBox="0 0 ${{W}} ${{H}}" class="w-full h-[190px] overflow-visible" role="img" aria-label="7-day daily token volume chart">${{grid}}${{bars}}</svg>`;
      bindChartHover(host);
    }}

    function renderModelShareChart(models) {{
      const host = document.getElementById('llm-model-chart');
      if (!host) return;
      if (!models.length) {{
        host.innerHTML = '<p class="text-xs text-zinc-500">No recorded usage in the last 7 days.</p>';
        return;
      }}
      const palette = ['#fafafa', '#34d399', '#a1a1aa', '#38bdf8', '#f59e0b', '#71717a'];
      const enriched = models.map((m, idx) => ({{
        ...m,
        totalTokens: Number(m.input_tokens || 0) + Number(m.output_tokens || 0),
        color: palette[idx % palette.length],
      }}));
      const grandTotal = enriched.reduce((acc, m) => acc + m.totalTokens, 0);
      const useTokens = grandTotal > 0;
      const denom = useTokens ? grandTotal : Math.max(1, enriched.reduce((acc, m) => acc + Number(m.requests || 0), 0));

      const stackBar = enriched.map(m => {{
        const val = useTokens ? m.totalTokens : Number(m.requests || 0);
        const pct = (val / denom) * 100;
        if (pct <= 0) return '';
        const tip = encodeTip(m.model, [
          {{ cls: 'text-zinc-400 uppercase text-[10px]', text: String(m.provider || '') }},
          {{ text: `${{formatNumber(m.totalTokens)}} tokens · ${{formatNumber(m.requests)}} req (${{Math.round(pct)}}%)` }},
        ]);
        return `<div class="h-full first:rounded-l-full last:rounded-r-full" style="width:${{pct.toFixed(2)}}%;background:${{m.color}}" data-tip="${{tip}}"></div>`;
      }}).join('');

      const rows = enriched.slice(0, 6).map(m => {{
        const val = useTokens ? m.totalTokens : Number(m.requests || 0);
        const pct = Math.round((val / denom) * 100);
        return `<div class="space-y-1">
          <div class="flex items-center justify-between gap-2 text-[11px]">
            <div class="min-w-0 flex items-center gap-2">
              <span class="w-2 h-2 rounded-sm shrink-0" style="background:${{m.color}}"></span>
              <span class="font-mono text-zinc-200 truncate">${{escapeHtml(m.model)}}</span>
              <span class="text-[10px] uppercase text-zinc-500 shrink-0">${{escapeHtml(m.provider)}}</span>
            </div>
            <span class="tabular-nums text-zinc-400 shrink-0">${{pct}}% · ${{formatCompact(val)}} ${{useTokens ? 'tok' : 'req'}}</span>
          </div>
          <div class="h-1.5 rounded-full bg-zinc-800 overflow-hidden"><div class="h-full rounded-full" style="width:${{Math.max(val > 0 ? 2 : 0, pct)}}%;background:${{m.color}}"></div></div>
        </div>`;
      }}).join('');

      host.innerHTML = `<div class="h-3 rounded-full bg-zinc-800 overflow-hidden flex gap-px">${{stackBar}}</div><div class="space-y-2.5 pt-1">${{rows}}</div>`;
      bindChartHover(host);
    }}

    function showToast(message, variant = 'info') {{
      const el = document.getElementById('toast');
      clearTimeout(toastTimer);
      el.textContent = message;
      el.className = 'fixed bottom-5 right-5 z-50 px-4 py-2.5 rounded-lg border text-xs font-medium shadow-xl ' + (
        variant === 'error'
          ? 'bg-rose-950/95 border-rose-500/40 text-rose-200'
          : variant === 'success'
            ? 'bg-emerald-950/95 border-emerald-500/40 text-emerald-200'
            : 'bg-surface-panel border-surface-borderStrong text-zinc-100'
      );
      toastTimer = setTimeout(() => el.classList.add('hidden'), 3500);
    }}

    function openConfirmModal(title, message, confirmLabel, onConfirm) {{
      document.getElementById('confirm-title').textContent = title;
      document.getElementById('confirm-message').textContent = message;
      document.getElementById('confirm-ok-btn').textContent = confirmLabel || 'Confirm';
      pendingConfirmAction = onConfirm;
      document.getElementById('confirm-modal').classList.remove('hidden');
    }}

    function closeConfirmModal() {{
      document.getElementById('confirm-modal').classList.add('hidden');
      pendingConfirmAction = null;
    }}

    document.getElementById('confirm-ok-btn').addEventListener('click', async () => {{
      const fn = pendingConfirmAction;
      closeConfirmModal();
      if (fn) await fn();
    }});

    document.addEventListener('keydown', (e) => {{
      if (e.key === 'Escape') {{
        closeEditModal();
        closeCreateUserModal();
        closeConfirmModal();
      }}
    }});

    function switchTab(tab, updateHash = true) {{
      if (!['users', 'analytics', 'reports', 'llm'].includes(tab)) tab = 'users';
      hideChartTooltip();
      activeTab = tab;
      document.getElementById('tab-users').classList.toggle('hidden', tab !== 'users');
      document.getElementById('tab-analytics').classList.toggle('hidden', tab !== 'analytics');
      document.getElementById('tab-reports').classList.toggle('hidden', tab !== 'reports');
      document.getElementById('tab-llm').classList.toggle('hidden', tab !== 'llm');

      ['users', 'analytics', 'reports', 'llm'].forEach(t => {{
        const btn = document.getElementById(`tab-btn-${{t}}`);
        if (!btn) return;
        const indicator = btn.querySelector('.tab-indicator');
        if (t === tab) {{
          btn.classList.remove('text-zinc-400', 'hover:text-zinc-200');
          btn.classList.add('text-white');
          if (indicator) indicator.classList.remove('hidden');
        }} else {{
          btn.classList.remove('text-white');
          btn.classList.add('text-zinc-400', 'hover:text-zinc-200');
          if (indicator) indicator.classList.add('hidden');
        }}
      }});
      if (updateHash && location.hash !== `#${{tab}}`) {{
        history.replaceState(null, '', `#${{tab}}`);
      }}
      if (tab === 'llm' && !loadedTabs.llm) loadLLMUsage();
      if (tab === 'analytics' && !loadedTabs.analytics) loadAnalytics();
      if (tab === 'reports' && !loadedTabs.reports) loadReports();
      if (tab === 'users' && !loadedTabs.users) loadUsers();
    }}

    function filterLLMLogs(query, windowValue = '7d') {{
      const input = document.getElementById('llm-search-input');
      const winSel = document.getElementById('llm-window-select');
      const clearBtn = document.getElementById('llm-clear-search-btn');
      if (input) input.value = query || '';
      if (winSel && windowValue) winSel.value = windowValue;
      if (clearBtn) clearBtn.classList.toggle('hidden', !(query || '').trim());
      switchTab('llm');
      loadLLMUsage(false);
    }}

    function handleLLMSearch() {{
      const val = document.getElementById('llm-search-input')?.value.trim() || '';
      const clearBtn = document.getElementById('llm-clear-search-btn');
      if (clearBtn) clearBtn.classList.toggle('hidden', !val);
      clearTimeout(llmSearchTimeout);
      llmSearchTimeout = setTimeout(() => loadLLMUsage(false), 350);
    }}

    function clearLLMSearch() {{
      const input = document.getElementById('llm-search-input');
      const clearBtn = document.getElementById('llm-clear-search-btn');
      if (input) input.value = '';
      if (clearBtn) clearBtn.classList.add('hidden');
      loadLLMUsage(false);
    }}

    function setAnalyticsSyncState(state, message) {{
      const dot = document.getElementById('analytics-sync-dot');
      const text = document.getElementById('analytics-sync-text');
      const btn = document.getElementById('analytics-refresh-btn');
      const icon = document.getElementById('analytics-refresh-icon');
      const label = document.getElementById('analytics-refresh-label');
      if (text) text.textContent = message;
      if (dot) {{
        dot.className = 'w-1.5 h-1.5 rounded-full ' + (
          state === 'live' ? 'bg-emerald-400'
          : state === 'syncing' ? 'bg-sky-400 animate-pulse'
          : state === 'error' ? 'bg-rose-400'
          : 'bg-zinc-500'
        );
      }}
      if (btn) btn.disabled = state === 'syncing';
      if (icon) icon.classList.toggle('animate-spin', state === 'syncing');
      if (label) label.textContent = state === 'syncing' ? 'Syncing...' : 'Refresh';
    }}

    function setAnalyticsRange(range) {{
      if (!['24h', '7d', '30d', 'all'].includes(range)) return;
      analyticsRange = range;
      document.querySelectorAll('.analytics-range-btn').forEach(btn => {{
        const active = btn.dataset.analyticsRange === range;
        btn.className = active
          ? 'analytics-range-btn px-2.5 py-1 rounded-md font-medium bg-zinc-800 text-white transition'
          : 'analytics-range-btn px-2.5 py-1 rounded-md font-medium text-zinc-400 hover:text-zinc-200 transition';
      }});
      loadAnalytics(false);
    }}

    function setPersonaChartMode(mode) {{
      if (!['user_messages', 'unique_users', 'llm_tokens'].includes(mode)) return;
      personaChartMode = mode;
      document.querySelectorAll('.persona-mode-btn').forEach(btn => {{
        const active = btn.dataset.personaMode === mode;
        btn.className = active
          ? 'persona-mode-btn px-2.5 py-1 rounded-md font-medium bg-zinc-800 text-white transition'
          : 'persona-mode-btn px-2.5 py-1 rounded-md font-medium text-zinc-400 hover:text-zinc-200 transition';
      }});
      if (lastAnalyticsData) renderAnalyticsPersonaChart(lastAnalyticsData.top_personas || []);
    }}

    function renderAnalyticsDailyChart(days) {{
      const host = document.getElementById('an-daily-chart');
      const peakEl = document.getElementById('an-daily-peak');
      if (!host) return;
      if (!days.length) {{
        host.innerHTML = '<p class="text-xs text-zinc-500">No daily activity recorded yet.</p>';
        if (peakEl) peakEl.textContent = '';
        return;
      }}
      const W = 720, H = 205;
      const ml = 38, mr = 14, mt = 14, mb = 28;
      const cw = W - ml - mr;
      const ch = H - mt - mb;
      const n = days.length;
      const step = cw / n;
      const barW = Math.max(6, Math.min(22, step * 0.62));
      const maxVal = Math.max(1, ...days.map(d => Number(d.active_users || 0)));
      const labelStep = n > 20 ? 5 : (n > 10 ? 2 : 1);

      const gridLines = [0, 0.5, 1].map(t => {{
        const y = mt + ch - ch * t;
        return `<line x1="${{ml}}" y1="${{y.toFixed(1)}}" x2="${{W - mr}}" y2="${{y.toFixed(1)}}" stroke="#24242a" stroke-dasharray="${{t === 0 ? '' : '3 3'}}"/>
                <text x="${{ml - 8}}" y="${{(y + 3.5).toFixed(1)}}" text-anchor="end" fill="#71717a" font-size="10" font-family="Inter, sans-serif">${{formatCompact(maxVal * t)}}</text>`;
      }}).join('');

      const xLabels = days.map((d, i) => {{
        if (i % labelStep !== 0 && i !== n - 1) return '';
        const x = ml + step * i + step / 2;
        return `<text x="${{x.toFixed(1)}}" y="${{H - 8}}" text-anchor="middle" fill="#71717a" font-size="10" font-family="Inter, sans-serif">${{escapeHtml(d.label)}}</text>`;
      }}).join('');

      const bars = days.map((d, i) => {{
        const cx = ml + step * i + step / 2;
        const bx = cx - barW / 2;
        const newU = Number(d.new_users || 0);
        const retU = Number(d.returning_users || 0);
        const tot = newU + retU;
        let curY = mt + ch;
        const segs = [];
        if (newU > 0) {{
          const sh = (newU / maxVal) * ch;
          curY -= sh;
          segs.push(`<rect x="${{bx.toFixed(1)}}" y="${{curY.toFixed(1)}}" width="${{barW.toFixed(1)}}" height="${{Math.max(1.5, sh).toFixed(1)}}" rx="1.5" fill="#a1a1aa"/>`);
        }}
        if (retU > 0) {{
          const sh = (retU / maxVal) * ch;
          curY -= sh;
          segs.push(`<rect x="${{bx.toFixed(1)}}" y="${{curY.toFixed(1)}}" width="${{barW.toFixed(1)}}" height="${{Math.max(1.5, sh).toFixed(1)}}" rx="1.5" fill="#10b981"/>`);
        }}
        if (tot === 0) {{
          segs.push(`<rect x="${{bx.toFixed(1)}}" y="${{(mt + ch - 2).toFixed(1)}}" width="${{barW.toFixed(1)}}" height="2" rx="1" fill="#27272a"/>`);
        }}
        const tip = encodeTip(d.day, [
          {{ text: `${{formatNumber(tot)}} active users` }},
          {{ cls: 'text-emerald-400', text: `${{formatNumber(retU)}} returning` }},
          {{ cls: 'text-zinc-300', text: `${{formatNumber(newU)}} new` }},
          {{ cls: 'text-zinc-400 pt-0.5 border-t border-zinc-800 mt-0.5', text: `${{formatNumber(d.messages || 0)}} user messages` }},
        ]);
        return `<g class="cursor-default" data-tip="${{tip}}"><rect x="${{(ml + step * i).toFixed(1)}}" y="${{mt}}" width="${{step.toFixed(1)}}" height="${{ch}}" fill="transparent"/>${{segs.join('')}}</g>`;
      }}).join('');

      host.innerHTML = `<svg viewBox="0 0 ${{W}} ${{H}}" class="w-full h-[210px] overflow-visible" role="img" aria-label="Daily new vs returning active users chart">${{gridLines}}${{xLabels}}${{bars}}</svg>`;
      bindChartHover(host);
      if (peakEl) peakEl.textContent = `Peak: ${{formatNumber(Math.max(0, ...days.map(d => Number(d.active_users || 0))))}} users/day`;
    }}

    function renderAnalyticsRetention(retention) {{
      const host = document.getElementById('an-retention-bars');
      const distHost = document.getElementById('an-day-dist');
      if (host) {{
        const rows = [
          {{ key: 'd1', label: 'Day 1+ return' }},
          {{ key: 'd3', label: 'Day 3+ return' }},
          {{ key: 'd7', label: 'Day 7+ return' }},
          {{ key: 'd30', label: 'Day 30+ return' }},
        ];
        host.innerHTML = rows.map(item => {{
          const r = (retention && retention[item.key]) || {{ eligible: 0, returned: 0, rate: 0 }};
          const pct = Number(r.rate || 0);
          return `<div class="space-y-1">
            <div class="flex items-center justify-between text-[11px] tabular-nums">
              <span class="text-zinc-300 font-medium">${{item.label}}</span>
              <span class="text-zinc-400">${{r.eligible ? `${{pct}}% · ${{formatNumber(r.returned)}} / ${{formatNumber(r.eligible)}}` : 'No eligible users'}}</span>
            </div>
            <div class="h-1.5 rounded-full bg-zinc-800 overflow-hidden"><div class="h-full rounded-full bg-emerald-400" style="width:${{r.eligible ? Math.max(pct > 0 ? 2 : 0, Math.min(100, pct)) : 0}}%"></div></div>
          </div>`;
        }}).join('');
      }}
      if (distHost) {{
        const dist = (retention && retention.day_distribution) || [];
        distHost.innerHTML = dist.length ? dist.map(item => {{
          const pct = Number(item.pct || 0);
          return `<div class="flex items-center gap-2 tabular-nums">
            <span class="w-16 text-zinc-400 shrink-0">${{escapeHtml(item.label)}}</span>
            <div class="flex-1 h-1.5 rounded-full bg-zinc-800 overflow-hidden"><div class="h-full rounded-full bg-zinc-300" style="width:${{pct > 0 ? Math.max(2, Math.min(100, pct)) : 0}}%"></div></div>
            <span class="w-14 text-right text-zinc-300 shrink-0">${{formatNumber(item.count)}} (${{Math.round(pct)}}%)</span>
          </div>`;
        }}).join('') : '<p class="text-zinc-500">No active users yet.</p>';
      }}
    }}

    function renderAnalyticsPersonaChart(personas) {{
      const host = document.getElementById('an-persona-chart');
      if (!host) return;
      if (!personas.length) {{
        host.innerHTML = '<p class="text-xs text-zinc-500">No persona activity recorded in this range.</p>';
        return;
      }}
      const palette = ['#fafafa', '#10b981', '#a1a1aa', '#38bdf8', '#f59e0b', '#71717a'];
      const sorted = [...personas].sort((a, b) => Number(b[personaChartMode] || 0) - Number(a[personaChartMode] || 0));
      const top = sorted.slice(0, 6);
      const total = Math.max(1, sorted.reduce((acc, p) => acc + Number(p[personaChartMode] || 0), 0));
      const unitLabel = personaChartMode === 'user_messages' ? 'msgs' : (personaChartMode === 'unique_users' ? 'users' : 'tok');

      const stackBar = top.map((p, idx) => {{
        const val = Number(p[personaChartMode] || 0);
        const pct = (val / total) * 100;
        if (pct <= 0) return '';
        const tip = encodeTip(p.name, [
          {{ text: `${{formatNumber(val)}} ${{unitLabel}} (${{Math.round(pct)}}%)` }},
          {{ cls: 'text-zinc-400', text: `${{formatNumber(p.unique_users)}} users · ${{formatNumber(p.returning_users)}} returning` }},
        ]);
        return `<div class="h-full first:rounded-l-full last:rounded-r-full" style="width:${{pct.toFixed(2)}}%;background:${{palette[idx % palette.length]}}" data-tip="${{tip}}"></div>`;
      }}).join('');

      const rows = top.map((p, idx) => {{
        const val = Number(p[personaChartMode] || 0);
        const pct = Math.round((val / total) * 100);
        const color = palette[idx % palette.length];
        return `<div class="space-y-1">
          <div class="flex items-center justify-between gap-2 text-[11px]">
            <div class="min-w-0 flex items-center gap-2">
              <span class="w-2 h-2 rounded-sm shrink-0" style="background:${{color}}"></span>
              <span class="font-medium text-zinc-100 truncate">${{escapeHtml(p.name)}}</span>
              <span class="text-[10px] text-zinc-500 shrink-0">${{escapeHtml(p.visibility || '')}}</span>
            </div>
            <span class="tabular-nums text-zinc-400 shrink-0">${{pct}}% · ${{formatCompact(val)}} ${{unitLabel}}</span>
          </div>
          <div class="h-1.5 rounded-full bg-zinc-800 overflow-hidden"><div class="h-full rounded-full" style="width:${{val > 0 ? Math.max(2, pct) : 0}}%;background:${{color}}"></div></div>
        </div>`;
      }}).join('');

      host.innerHTML = `<div class="h-3 rounded-full bg-zinc-800 overflow-hidden flex gap-px">${{stackBar}}</div><div class="grid grid-cols-1 md:grid-cols-2 gap-x-6 gap-y-2.5 pt-1">${{rows}}</div>`;
      bindChartHover(host);
    }}

    function renderAnalyticsPersonas() {{
      const tbody = document.getElementById('an-personas-tbody');
      if (!tbody) return;
      const personas = (lastAnalyticsData && lastAnalyticsData.top_personas) || [];
      const query = (document.getElementById('an-persona-search')?.value || '').trim().toLowerCase();
      const filtered = query
        ? personas.filter(p => `${{p.name}} ${{p.creator_name}} ${{p.persona_id}}`.toLowerCase().includes(query))
        : personas;

      if (!filtered.length) {{
        tbody.innerHTML = '<tr><td colspan="10" class="py-6 text-center text-zinc-500">No personas match the current filter.</td></tr>';
        return;
      }}

      tbody.innerHTML = filtered.map((p, idx) => {{
        const visBadge = p.visibility === 'public'
          ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20'
          : p.visibility === 'private'
            ? 'bg-zinc-800 text-zinc-300 border-surface-borderStrong'
            : 'bg-rose-500/10 text-rose-300 border-rose-500/20';
        const lastStr = p.last_chat_at ? new Date(p.last_chat_at).toLocaleString() : '—';
        const filterVal = escapeHtml(p.persona_id || p.name || '');
        return `<tr class="hover:bg-surface-hover/60 transition">
          <td class="py-2.5 pr-2 text-zinc-500 tabular-nums">${{idx + 1}}</td>
          <td class="py-2.5 px-2">
            <button type="button" data-filter-log="${{filterVal}}" class="text-left group">
              <div class="font-medium text-white group-hover:underline">${{escapeHtml(p.name)}}</div>
              <div class="flex items-center gap-1.5 mt-0.5">
                <span class="px-1.5 py-0.5 rounded text-[9px] font-medium border ${{visBadge}}">${{escapeHtml(p.visibility || 'unknown')}}</span>
                ${{p.creator_name ? `<span class="text-[10px] text-zinc-500">${{escapeHtml(p.creator_name)}}</span>` : ''}}
              </div>
            </button>
          </td>
          <td class="py-2.5 px-2 text-right tabular-nums text-white font-medium">${{formatNumber(p.user_messages)}}</td>
          <td class="py-2.5 px-2 text-right tabular-nums">${{formatNumber(p.unique_users)}}</td>
          <td class="py-2.5 px-2 text-right tabular-nums ${{p.returning_users > 0 ? 'text-emerald-400' : 'text-zinc-500'}}">${{formatNumber(p.returning_users)}}</td>
          <td class="py-2.5 px-2 text-right tabular-nums">${{formatNumber(p.llm_requests)}}</td>
          <td class="py-2.5 px-2 text-right tabular-nums">${{formatNumber(p.llm_tokens)}}</td>
          <td class="py-2.5 px-2 text-right tabular-nums">${{p.avg_latency_ms ? `${{formatNumber(Math.round(p.avg_latency_ms))}}` : '—'}}</td>
          <td class="py-2.5 px-2 text-right tabular-nums text-zinc-400">${{formatNumber(p.likes_count)}}</td>
          <td class="py-2.5 pl-2 text-right tabular-nums whitespace-nowrap text-[11px] text-zinc-400">${{escapeHtml(lastStr)}}</td>
        </tr>`;
      }}).join('');
    }}

    function renderAnalyticsUsers() {{
      const tbody = document.getElementById('an-users-tbody');
      if (!tbody) return;
      const users = (lastAnalyticsData && lastAnalyticsData.returning_users_list) || [];
      const query = (document.getElementById('an-user-search')?.value || '').trim().toLowerCase();
      const statusFilter = document.getElementById('an-user-status-filter')?.value || 'all';
      const filtered = users.filter(u => {{
        if (statusFilter === 'returning_any' && !u.is_returning) return false;
        if (statusFilter !== 'all' && statusFilter !== 'returning_any' && u.status !== statusFilter) return false;
        if (query && !`${{u.name}} ${{u.email}} ${{u.username}} ${{u.favorite_persona_name}}`.toLowerCase().includes(query)) return false;
        return true;
      }});

      if (!filtered.length) {{
        tbody.innerHTML = '<tr><td colspan="7" class="py-6 text-center text-zinc-500">No users match the current filters.</td></tr>';
        return;
      }}

      const statusMeta = {{
        power: ['Power', 'bg-emerald-500/15 text-emerald-300 border-emerald-500/25'],
        returning: ['Returning', 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20'],
        new: ['New', 'bg-sky-500/10 text-sky-300 border-sky-500/20'],
        active: ['Active', 'bg-zinc-800 text-zinc-300 border-surface-borderStrong'],
        inactive: ['Inactive', 'bg-zinc-800/60 text-zinc-500 border-surface-border'],
      }};

      tbody.innerHTML = filtered.map(u => {{
        const [label, cls] = statusMeta[u.status] || statusMeta.inactive;
        const lastStr = u.last_active_at ? new Date(u.last_active_at).toLocaleString() : '—';
        const filterVal = escapeHtml(u.email || u.username || u.user_id || '');
        return `<tr class="hover:bg-surface-hover/60 transition">
          <td class="py-2.5 pr-3">
            <button type="button" data-filter-log="${{filterVal}}" class="text-left group">
              <div class="font-medium text-white group-hover:underline">${{escapeHtml(u.name || 'Unnamed')}}</div>
              <div class="text-[11px] text-zinc-400">${{escapeHtml(u.email || (u.username ? `@${{u.username}}` : u.user_id))}}</div>
            </button>
          </td>
          <td class="py-2.5 px-2 whitespace-nowrap"><span class="px-2 py-0.5 rounded-full text-[10px] font-medium border ${{cls}}">${{label}}</span></td>
          <td class="py-2.5 px-2 text-right tabular-nums text-white font-medium">${{formatNumber(u.active_days)}}</td>
          <td class="py-2.5 px-2 text-right tabular-nums">${{formatNumber(u.total_messages)}}${{u.messages_in_range !== u.total_messages ? ` <span class="text-[10px] text-zinc-500">(${{formatNumber(u.messages_in_range)}})</span>` : ''}}</td>
          <td class="py-2.5 px-2 text-right tabular-nums">${{formatNumber(u.personas_chatted)}}</td>
          <td class="py-2.5 px-2 text-zinc-300">${{escapeHtml(u.favorite_persona_name || '—')}}</td>
          <td class="py-2.5 pl-2 text-right tabular-nums whitespace-nowrap text-[11px] text-zinc-400">${{escapeHtml(lastStr)}}</td>
        </tr>`;
      }}).join('');
    }}

    document.getElementById('an-personas-tbody').addEventListener('click', (e) => {{
      const btn = e.target.closest('button[data-filter-log]');
      if (!btn) return;
      filterLLMLogs(btn.dataset.filterLog || '', analyticsRange === '24h' ? '24h' : analyticsRange);
    }});

    document.getElementById('an-users-tbody').addEventListener('click', (e) => {{
      const btn = e.target.closest('button[data-filter-log]');
      if (!btn) return;
      filterLLMLogs(btn.dataset.filterLog || '', analyticsRange === '24h' ? '24h' : analyticsRange);
    }});

    document.getElementById('llm-recent-usage').addEventListener('click', (e) => {{
      const btn = e.target.closest('button[data-filter-log]');
      if (!btn) return;
      const winVal = document.getElementById('llm-window-select')?.value || '24h';
      filterLLMLogs(btn.dataset.filterLog || '', winVal);
    }});

    async function loadAnalytics(isManual = false) {{
      const seq = ++analyticsRequestSeq;
      const errorBanner = document.getElementById('analytics-error-banner');
      const errorText = document.getElementById('analytics-error-text');
      setAnalyticsSyncState('syncing', 'Syncing...');

      try {{
        const url = `/api/auth/admin/analytics/?range=${{encodeURIComponent(analyticsRange)}}`;
        const response = await fetch(url, {{
          cache: 'no-store',
          credentials: 'same-origin',
          headers: {{ 'Accept': 'application/json' }},
        }});
        if (seq !== analyticsRequestSeq) return;
        if (!response.ok) {{
          throw new Error(response.status === 403 ? 'Session expired — reload the page to sign in again.' : `HTTP ${{response.status}}`);
        }}
        const data = await response.json();
        if (seq !== analyticsRequestSeq) return;
        loadedTabs.analytics = true;
        lastAnalyticsData = data;
        if (errorBanner) errorBanner.classList.add('hidden');

        const ov = data.overview || {{}};
        const rangeLabel = analyticsRange === 'all' ? 'All time' : analyticsRange;
        document.getElementById('an-active-label').textContent = `Active Users · ${{rangeLabel}}`;
        document.getElementById('an-returning-label').textContent = `Returning · ${{rangeLabel}}`;
        document.getElementById('an-messages-label').textContent = `User Messages · ${{rangeLabel}}`;
        document.getElementById('an-active').textContent = formatNumber(ov.active_users_in_range);
        document.getElementById('an-active-breakdown').textContent =
          `DAU ${{formatNumber(ov.dau)}} · WAU ${{formatNumber(ov.wau)}} · MAU ${{formatNumber(ov.mau)}}`;
        document.getElementById('an-returning').textContent = formatNumber(ov.returning_users_in_range);
        document.getElementById('an-returning-breakdown').textContent =
          `${{ov.returning_rate_in_range || 0}}% returning · ${{formatNumber(ov.new_chatters_in_range)}} new`;
        document.getElementById('an-returning-all').textContent = `${{ov.returning_rate_all_time || 0}}%`;
        document.getElementById('an-returning-all-breakdown').textContent =
          `${{formatNumber(ov.returning_users_all_time)}} / ${{formatNumber(ov.users_who_chatted)}} chatters (2+ days)`;
        document.getElementById('an-messages').textContent = formatNumber(ov.messages_in_range);
        document.getElementById('an-messages-breakdown').textContent =
          `${{ov.avg_messages_per_active_user || 0}} avg/user${{ov.guest_messages_in_range ? ` · ${{formatNumber(ov.guest_messages_in_range)}} guest` : ''}}`;
        document.getElementById('an-power').textContent = formatNumber(ov.power_users_3plus_days);
        document.getElementById('an-power-breakdown').textContent =
          `${{ov.avg_active_days_per_chatter || 0}} avg active days / chatter`;

        const tabCountAn = document.getElementById('tab-count-analytics');
        if (tabCountAn) tabCountAn.textContent = formatNumber(ov.wau);
        const anTz = document.getElementById('an-tz-label');
        if (anTz) anTz.textContent = data.timezone === 'Asia/Kolkata' ? 'IST (UTC+5:30)' : (data.timezone || 'UTC');

        renderAnalyticsDailyChart(data.daily_activity || []);
        renderAnalyticsRetention(data.retention || {{}});
        renderAnalyticsPersonaChart(data.top_personas || []);
        renderAnalyticsPersonas();
        renderAnalyticsUsers();

        const syncedAt = data.generated_at ? new Date(data.generated_at) : new Date();
        setAnalyticsSyncState('live', `Synced ${{syncedAt.toLocaleTimeString()}}`);
        if (isManual) showToast('Usage & retention analytics updated.', 'success');
      }} catch (err) {{
        if (seq !== analyticsRequestSeq) return;
        setAnalyticsSyncState('error', 'Sync failed');
        if (errorText) errorText.textContent = `Unable to load analytics: ${{err.message}}`;
        if (errorBanner) errorBanner.classList.remove('hidden');
        if (isManual) showToast('Failed to refresh analytics.', 'error');
      }}
    }}

    function handleReportSearch() {{
      clearTimeout(reportSearchTimeout);
      reportSearchTimeout = setTimeout(loadReports, 300);
    }}

    async function loadReports() {{
      const tbody = document.getElementById('reports-table-body');
      tbody.innerHTML = '<tr><td colspan="7" class="py-10 text-center text-zinc-500">Loading reports...</td></tr>';

      const search = document.getElementById('report-search-input')?.value.trim() || '';
      const status = document.getElementById('filter-report-status')?.value || 'all';
      const type = document.getElementById('filter-report-type')?.value || 'all';

      let url = `/api/auth/admin/reports/?status=${{encodeURIComponent(status)}}&content_type=${{encodeURIComponent(type)}}`;
      if (search) url += `&search=${{encodeURIComponent(search)}}`;

      try {{
        const res = await fetch(url, {{ cache: 'no-store', credentials: 'same-origin' }});
        if (!res.ok) throw new Error(res.status === 403 ? 'Session expired (reload to sign in)' : `HTTP ${{res.status}}`);
        const data = await res.json();
        loadedTabs.reports = true;
        currentReports = data.reports || [];
        renderReports(currentReports);
        if (data.stats) {{
          const pending = Number(data.stats.pending_reports || 0);
          const total = Number(data.stats.total_reports || 0);
          const statEl = document.getElementById('stat-reports');
          const totalEl = document.getElementById('stat-reports-total');
          const tabEl = document.getElementById('tab-count-reports');
          if (statEl) {{
            statEl.textContent = formatNumber(pending);
            statEl.className = `text-2xl font-semibold mt-1.5 tabular-nums ${{pending ? 'text-amber-400' : 'text-white'}}`;
          }}
          if (totalEl) totalEl.textContent = `${{formatNumber(total)}} total logged`;
          if (tabEl) {{
            tabEl.textContent = formatNumber(pending);
            tabEl.className = `tabular-nums text-[10px] px-1.5 py-0.5 rounded ${{pending ? 'bg-amber-500/15 text-amber-400 border border-amber-500/25' : 'bg-zinc-800 text-zinc-400'}}`;
          }}
        }}
      }} catch (err) {{
        tbody.innerHTML = `<tr><td colspan="7" class="py-10 text-center text-rose-400">Failed to load reports: ${{escapeHtml(err.message)}}</td></tr>`;
      }}
    }}

    function renderReports(reports) {{
      const tbody = document.getElementById('reports-table-body');
      if (!reports.length) {{
        tbody.innerHTML = '<tr><td colspan="7" class="py-10 text-center text-zinc-500">No reports match the current filters.</td></tr>';
        return;
      }}

      tbody.innerHTML = reports.map(r => {{
        const caseNum = (r.id || '').replace(/-/g, '').slice(0, 8).toUpperCase();
        const dateStr = r.created_at ? new Date(r.created_at).toLocaleString() : '—';

        const statusMap = {{
          pending: 'bg-amber-500/10 text-amber-400 border-amber-500/20',
          reviewed: 'bg-sky-500/10 text-sky-400 border-sky-500/20',
          actioned: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20',
          dismissed: 'bg-zinc-800 text-zinc-400 border-zinc-700',
        }};
        const statusCls = statusMap[r.status] || statusMap.dismissed;
        const statusLabel = escapeHtml((r.status || 'dismissed').charAt(0).toUpperCase() + (r.status || 'dismissed').slice(1));

        const typeBadge = r.content_type === 'persona'
          ? '<span class="px-1.5 py-0.5 rounded text-[10px] font-medium bg-zinc-800 text-zinc-300 border border-surface-borderStrong">Persona</span>'
          : '<span class="px-1.5 py-0.5 rounded text-[10px] font-medium bg-zinc-800/60 text-zinc-400 border border-surface-border">Message</span>';

        const safeId = escapeHtml(r.id);
        return `
          <tr class="hover:bg-surface-hover/60 transition">
            <td class="py-3 px-4 whitespace-nowrap">
              <span class="font-mono text-[11px] text-zinc-300">#${{escapeHtml(caseNum)}}</span>
              <div class="text-[10px] text-zinc-500 mt-0.5">${{escapeHtml(dateStr)}}</div>
            </td>
            <td class="py-3 px-4 whitespace-nowrap">
              <span class="px-2 py-0.5 rounded-full text-[10px] font-medium border ${{statusCls}}">${{statusLabel}}</span>
            </td>
            <td class="py-3 px-4">
              <div class="font-medium text-white">${{escapeHtml(r.persona_name || 'Companion')}}</div>
              <div class="mt-1">${{typeBadge}}</div>
            </td>
            <td class="py-3 px-4 text-zinc-200">${{escapeHtml(r.reason)}}</td>
            <td class="py-3 px-4 max-w-xs">
              ${{r.reported_text ? `<div class="truncate text-zinc-300">"${{escapeHtml(r.reported_text)}}"</div>` : ''}}
              ${{r.details ? `<div class="text-[10px] text-zinc-500 mt-1">Note: ${{escapeHtml(r.details)}}</div>` : ''}}
            </td>
            <td class="py-3 px-4 whitespace-nowrap">
              <div class="text-zinc-200">${{escapeHtml(r.reporter_email || 'Anonymous')}}</div>
              <div class="text-[10px] font-mono text-zinc-500">${{escapeHtml(r.user_identifier ? r.user_identifier.slice(0, 12) + '...' : '')}}</div>
            </td>
            <td class="py-3 px-4 text-right whitespace-nowrap space-x-1">
              ${{r.status === 'pending' ? `
                <button type="button" data-report-action="status" data-id="${{safeId}}" data-status="reviewed" class="px-2.5 py-1 rounded-md border border-surface-borderStrong bg-surface-subtle hover:bg-surface-hover text-zinc-200 text-[11px] font-medium">Review</button>
                <button type="button" data-report-action="status" data-id="${{safeId}}" data-status="actioned" class="px-2.5 py-1 rounded-md bg-emerald-600/20 text-emerald-300 hover:bg-emerald-600/30 text-[11px] font-medium border border-emerald-500/30">Action</button>
                <button type="button" data-report-action="status" data-id="${{safeId}}" data-status="dismissed" class="px-2.5 py-1 rounded-md border border-surface-border text-zinc-400 hover:text-white text-[11px] font-medium">Dismiss</button>
              ` : `
                <button type="button" data-report-action="status" data-id="${{safeId}}" data-status="pending" class="px-2.5 py-1 rounded-md border border-surface-border bg-surface-subtle text-zinc-300 hover:bg-surface-hover text-[11px] font-medium">Reopen</button>
                <button type="button" data-report-action="delete" data-id="${{safeId}}" class="px-2.5 py-1 rounded-md bg-rose-500/10 text-rose-300 hover:bg-rose-500/20 text-[11px] font-medium border border-rose-500/25">Delete</button>
              `}}
            </td>
          </tr>
        `;
      }}).join('');
    }}

    document.getElementById('reports-table-body').addEventListener('click', (e) => {{
      const btn = e.target.closest('button[data-report-action]');
      if (!btn) return;
      const id = btn.dataset.id;
      if (btn.dataset.reportAction === 'status') {{
        updateReportStatus(id, btn.dataset.status);
      }} else if (btn.dataset.reportAction === 'delete') {{
        openConfirmModal('Delete report record', 'This permanently removes the moderation report entry from the database.', 'Delete Report', () => deleteReport(id));
      }}
    }});

    async function updateReportStatus(reportId, newStatus) {{
      try {{
        const res = await fetch(`/api/auth/admin/reports/${{encodeURIComponent(reportId)}}/`, {{
          method: 'PATCH',
          headers: {{ 'Content-Type': 'application/json', 'X-CSRFToken': consoleCsrfToken }},
          body: JSON.stringify({{ status: newStatus }}),
        }});
        if (!res.ok) throw new Error(`HTTP ${{res.status}}`);
        showToast(`Report marked as ${{newStatus}}.`, 'success');
        loadReports();
      }} catch (err) {{
        showToast('Failed to update report: ' + err.message, 'error');
      }}
    }}

    async function deleteReport(reportId) {{
      try {{
        const res = await fetch(`/api/auth/admin/reports/${{encodeURIComponent(reportId)}}/`, {{
          method: 'DELETE',
          headers: {{ 'X-CSRFToken': consoleCsrfToken }},
        }});
        if (!res.ok) throw new Error(`HTTP ${{res.status}}`);
        showToast('Report deleted.', 'success');
        loadReports();
      }} catch (err) {{
        showToast('Failed to delete report: ' + err.message, 'error');
      }}
    }}

    function setLLMSyncState(state, message) {{
      const dot = document.getElementById('llm-sync-dot');
      const text = document.getElementById('llm-sync-text');
      const btn = document.getElementById('llm-refresh-btn');
      const icon = document.getElementById('llm-refresh-icon');
      const label = document.getElementById('llm-refresh-label');
      if (text) text.textContent = message;
      if (dot) {{
        dot.className = 'w-1.5 h-1.5 rounded-full ' + (
          state === 'live' ? 'bg-emerald-400'
          : state === 'syncing' ? 'bg-sky-400 animate-pulse'
          : state === 'error' ? 'bg-rose-400'
          : 'bg-zinc-500'
        );
      }}
      if (btn) btn.disabled = state === 'syncing';
      if (icon) icon.classList.toggle('animate-spin', state === 'syncing');
      if (label) label.textContent = state === 'syncing' ? 'Syncing...' : 'Refresh';
    }}

    async function loadLLMUsage(isManual = false) {{
      const seq = ++llmRequestSeq;
      const quotaCards = document.getElementById('llm-quota-cards');
      const errorBanner = document.getElementById('llm-error-banner');
      const errorText = document.getElementById('llm-error-text');
      setLLMSyncState('syncing', 'Syncing...');

      try {{
        const recentWindow = document.getElementById('llm-window-select')?.value || '24h';
        const recentLimit = document.getElementById('llm-limit-select')?.value || '50';
        const search = document.getElementById('llm-search-input')?.value.trim() || '';
        const params = new URLSearchParams({{
          recent_window: recentWindow,
          recent_limit: recentLimit,
        }});
        if (search) params.set('search', search);
        const clearBtn = document.getElementById('llm-clear-search-btn');
        if (clearBtn) clearBtn.classList.toggle('hidden', !search);

        const response = await fetch(`/api/llm/usage/?${{params.toString()}}`, {{
          cache: 'no-store',
          credentials: 'same-origin',
          headers: {{ 'Accept': 'application/json' }},
        }});
        if (seq !== llmRequestSeq) return;
        if (!response.ok) {{
          throw new Error(response.status === 403 ? 'Session expired — reload the page to sign in again.' : `HTTP ${{response.status}}`);
        }}
        const data = await response.json();
        if (seq !== llmRequestSeq) return;
        loadedTabs.llm = true;

        if (errorBanner) errorBanner.classList.add('hidden');
        const summary = data.summary || {{}};
        const requestCount = Number(summary.requests || 0);
        const successes = Number(summary.successes || 0);
        const failures = Number(summary.failures || 0);
        const rateLimited = Number(summary.rate_limited || 0);
        const tokensIn = Number(summary.input_tokens || 0);
        const tokensOut = Number(summary.output_tokens || 0);
        const totalTokens = tokensIn + tokensOut;

        const tabCountLlm = document.getElementById('tab-count-llm');
        if (tabCountLlm) tabCountLlm.textContent = formatNumber(requestCount);
        const tzLabel = document.getElementById('llm-tz-label');
        if (tzLabel) tzLabel.textContent = data.timezone === 'Asia/Kolkata' ? 'IST (UTC+5:30)' : (data.timezone || 'UTC');

        document.getElementById('llm-requests').textContent = formatNumber(requestCount);
        document.getElementById('llm-request-breakdown').textContent =
          `${{formatNumber(successes)}} ok · ${{formatNumber(failures)}} failed · ${{formatNumber(rateLimited)}} rate-limited`;
        document.getElementById('llm-tokens').textContent = formatNumber(totalTokens);
        document.getElementById('llm-token-breakdown').textContent =
          `${{formatNumber(tokensIn)}} in · ${{formatNumber(tokensOut)}} out`;
        document.getElementById('llm-success-rate').textContent =
          `${{requestCount ? Math.round((successes / requestCount) * 100) : 0}}%`;
        document.getElementById('llm-latency').textContent =
          `${{formatNumber(Math.round(summary.average_latency_ms || 0))}} ms`;

        lastLLMData = data;
        renderHourlyChart(data.hourly || []);
        renderOutcomeChart(summary);
        renderDailyChart(data.daily || []);
        renderModelShareChart(data.models || []);

        const quotas = data.quota_snapshots || [];
        quotaCards.innerHTML = quotas.length ? quotas.map(quota => {{
          const model = escapeHtml(quota.model);
          const tokenLimit = quota.rate_limit_limit_tokens;
          const tokenRemaining = quota.rate_limit_remaining_tokens;
          const requestLimit = quota.rate_limit_limit_requests;
          const requestRemaining = quota.rate_limit_remaining_requests;
          const hasTokenQuota = tokenLimit != null && tokenRemaining != null && Number(tokenLimit) > 0;
          const tokenPercent = hasTokenQuota
            ? Math.max(0, Math.min(100, (Number(tokenRemaining) / Number(tokenLimit)) * 100)) : null;
          const observedAt = quota.observed_at ? new Date(quota.observed_at).toLocaleString() : '—';
          return `
            <div class="rounded-lg bg-surface-base border border-surface-border p-3.5 space-y-2">
              <div class="flex items-center justify-between gap-2">
                <span class="text-xs font-medium text-white font-mono">${{model}}</span>
                <span class="text-[10px] text-zinc-500 tabular-nums">${{escapeHtml(observedAt)}}</span>
              </div>
              ${{hasTokenQuota ? `
                <div class="flex justify-between text-[11px] text-zinc-400 tabular-nums"><span>Tokens remaining</span><span>${{formatNumber(tokenRemaining)}} / ${{formatNumber(tokenLimit)}}</span></div>
                <div class="h-1.5 rounded-full bg-zinc-800 overflow-hidden"><div class="h-full bg-zinc-200 rounded-full" style="width:${{tokenPercent}}%"></div></div>
                <p class="text-[10px] text-zinc-500">Reset: ${{escapeHtml(quota.rate_limit_reset_tokens || 'not reported')}}</p>
              ` : '<p class="text-[11px] text-zinc-500">Token quota headers not reported</p>'}}
              ${{requestLimit != null && requestRemaining != null
                ? `<p class="text-[11px] text-zinc-400 tabular-nums">Requests: ${{formatNumber(requestRemaining)}} / ${{formatNumber(requestLimit)}} · reset ${{escapeHtml(quota.rate_limit_reset_requests || 'unknown')}}</p>`
                : ''}}
            </div>`;
        }}).join('') : '<p class="text-xs text-zinc-500">No Groq quota headers observed yet.</p>';

        const models = data.models || [];
        document.getElementById('llm-model-usage').innerHTML = models.length ? models.map(model => {{
          const tokens = Number(model.input_tokens || 0) + Number(model.output_tokens || 0);
          const ok = Number(model.successes || 0);
          const rl = Number(model.rate_limited || 0);
          const fail = Number(model.failures != null ? model.failures : Math.max(0, Number(model.requests || 0) - ok - rl));
          return `<tr>
            <td class="py-2 pr-3"><span class="text-[10px] uppercase tracking-wider text-zinc-500">${{escapeHtml(model.provider)}}</span><br><span class="font-mono text-zinc-100">${{escapeHtml(model.model)}}</span></td>
            <td class="py-2 px-2 text-right tabular-nums">${{formatNumber(model.requests)}}</td>
            <td class="py-2 px-2 text-right tabular-nums whitespace-nowrap text-[11px]"><span class="text-emerald-400">${{formatNumber(ok)}}</span><span class="text-zinc-600"> / </span><span class="${{rl ? 'text-amber-400' : 'text-zinc-500'}}">${{formatNumber(rl)}}</span><span class="text-zinc-600"> / </span><span class="${{fail ? 'text-rose-400' : 'text-zinc-500'}}">${{formatNumber(fail)}}</span></td>
            <td class="py-2 px-2 text-right tabular-nums">${{formatNumber(tokens)}}</td>
            <td class="py-2 pl-2 text-right tabular-nums">${{formatNumber(Math.round(model.average_latency_ms || 0))}}</td>
          </tr>`;
        }}).join('') : '<tr><td colspan="5" class="py-4 text-center text-zinc-500">No recorded usage in the last 7 days.</td></tr>';

        const recent = data.recent || [];
        const recentMeta = document.getElementById('llm-recent-meta');
        if (recentMeta) {{
          const winLbl = (data.recent_window || '24h') === 'all' ? 'all time' : (data.recent_window || '24h');
          const totalMatch = Number(data.recent_total != null ? data.recent_total : recent.length);
          recentMeta.textContent = `Showing ${{formatNumber(recent.length)}} of ${{formatNumber(totalMatch)}} · ${{winLbl}}`;
        }}
        document.getElementById('llm-recent-usage').innerHTML = recent.length ? recent.map(item => {{
          const tokens = item.input_tokens == null && item.output_tokens == null
            ? '—' : formatNumber(Number(item.input_tokens || 0) + Number(item.output_tokens || 0));
          const detail = item.error_type || (item.response_status ? `HTTP ${{item.response_status}}` : '—');
          const statusColor = item.status === 'success' ? 'text-emerald-400'
            : item.status === 'rate_limited' ? 'text-amber-400' : 'text-rose-400';

          let userHtml = '<span class="text-zinc-600">—</span>';
          if (item.user_is_guest) {{
            userHtml = '<span class="px-1.5 py-0.5 rounded bg-zinc-800/80 border border-surface-border text-[10px] text-zinc-400">Guest</span>';
          }} else if (item.user_name || item.user_email || item.user_username || item.user_id) {{
            const primaryUser = item.user_name || (item.user_username ? `@${{item.user_username}}` : '') || item.user_email || String(item.user_id || '').slice(0, 12);
            const secondaryUser = item.user_email || (item.user_username ? `@${{item.user_username}}` : '') || (item.user_id ? String(item.user_id).slice(0, 12) : '');
            const filterUser = escapeHtml(item.user_email || item.user_username || item.user_id || '');
            userHtml = `<button type="button" data-filter-log="${{filterUser}}" class="text-left group max-w-[160px] block">
              <div class="text-zinc-100 font-medium truncate group-hover:underline">${{escapeHtml(primaryUser)}}</div>
              ${{secondaryUser && secondaryUser !== primaryUser ? `<div class="text-[10px] text-zinc-500 truncate">${{escapeHtml(secondaryUser)}}</div>` : ''}}
            </button>`;
          }}

          let personaHtml = '<span class="text-zinc-600">—</span>';
          if (item.persona_name || item.persona_id) {{
            const pLabel = item.persona_name || String(item.persona_id || '').slice(0, 12);
            const filterPersona = escapeHtml(item.persona_id || item.persona_name || '');
            personaHtml = `<button type="button" data-filter-log="${{filterPersona}}" class="text-left group max-w-[150px] block">
              <div class="text-zinc-100 font-medium truncate group-hover:underline">${{escapeHtml(pLabel)}}</div>
              ${{item.persona_visibility ? `<div class="text-[10px] text-zinc-500">${{escapeHtml(item.persona_visibility)}}</div>` : ''}}
            </button>`;
          }}

          return `<tr class="hover:bg-surface-hover/40 transition">
            <td class="py-2 pr-3 whitespace-nowrap text-zinc-400 tabular-nums">${{escapeHtml(new Date(item.created_at).toLocaleString())}}</td>
            <td class="py-2 px-2 align-top">${{userHtml}}</td>
            <td class="py-2 px-2 align-top">${{personaHtml}}</td>
            <td class="py-2 px-2"><span class="text-[10px] uppercase tracking-wider text-zinc-500">${{escapeHtml(item.provider)}}</span><br><span class="font-mono text-zinc-100">${{escapeHtml(item.model)}}</span></td>
            <td class="py-2 px-2 whitespace-nowrap"><span class="px-1.5 py-0.5 rounded bg-zinc-800/80 border border-surface-border text-[10px] font-mono text-zinc-300">${{escapeHtml(item.purpose || 'chat')}}</span></td>
            <td class="py-2 px-2 font-medium ${{statusColor}}">${{escapeHtml(item.status)}}</td>
            <td class="py-2 px-2 text-right tabular-nums">${{tokens}}</td>
            <td class="py-2 px-2 text-right tabular-nums">${{formatNumber(item.duration_ms)}} ms</td>
            <td class="py-2 pl-2 text-zinc-500 font-mono text-[11px]">${{escapeHtml(detail)}}</td>
          </tr>`;
        }}).join('') : '<tr><td colspan="9" class="py-4 text-center text-zinc-500">No provider attempts match the current filters.</td></tr>';

        const syncedAt = data.generated_at ? new Date(data.generated_at) : new Date();
        setLLMSyncState('live', `Synced ${{syncedAt.toLocaleTimeString()}}`);
        if (isManual) showToast('LLM telemetry updated.', 'success');
      }} catch (err) {{
        if (seq !== llmRequestSeq) return;
        setLLMSyncState('error', 'Sync failed');
        if (errorText) errorText.textContent = `Unable to load LLM telemetry: ${{err.message}}`;
        if (errorBanner) errorBanner.classList.remove('hidden');
        if (isManual) showToast('Failed to refresh LLM telemetry.', 'error');
      }}
    }}

    async function loadUsers() {{
      const search = document.getElementById('user-search-input').value.trim();
      const provider = document.getElementById('filter-provider').value;
      const active = document.getElementById('filter-active').value;

      const filters = new URLSearchParams();
      if (search) filters.set('search', search);
      if (provider !== 'all') filters.set('auth_provider', provider);
      if (active !== 'all') filters.set('is_active', active);
      const query = filters.toString();
      const url = `/api/auth/admin/users/${{query ? `?${{query}}` : ''}}`;

      try {{
        const res = await fetch(url, {{ cache: 'no-store', credentials: 'same-origin' }});
        if (!res.ok) throw new Error(res.status === 403 ? 'Session expired (reload to sign in)' : `HTTP ${{res.status}}`);
        const data = await res.json();
        loadedTabs.users = true;
        currentUsers = data.users || [];
        renderUsers(currentUsers);
        if (data.stats) {{
          const s = data.stats;
          const total = Number(s.total_users || 0);
          const google = Number(s.google_users || 0);
          const googlePct = Math.round((google / Math.max(total, 1)) * 100);
          const supers = Number(s.superuser_users || 0);
          document.getElementById('stat-total').textContent = formatNumber(total);
          document.getElementById('stat-active').textContent = `${{formatNumber(s.active_users)}} active`;
          document.getElementById('tab-count-users').textContent = formatNumber(total);
          const googleEl = document.getElementById('stat-google');
          const googlePctEl = document.getElementById('stat-google-pct');
          const localEl = document.getElementById('stat-local');
          const verifiedEl = document.getElementById('stat-verified');
          const staffEl = document.getElementById('stat-staff');
          const superEl = document.getElementById('stat-superusers');
          if (googleEl) googleEl.textContent = formatNumber(google);
          if (googlePctEl) googlePctEl.textContent = `${{googlePct}}% of users`;
          if (localEl) localEl.textContent = formatNumber(s.local_users);
          if (verifiedEl) verifiedEl.textContent = `${{formatNumber(s.verified_users)}} verified`;
          if (staffEl) staffEl.textContent = formatNumber(s.staff_users);
          if (superEl) superEl.textContent = `${{formatNumber(supers)}} superuser${{supers !== 1 ? 's' : ''}}`;
        }}
      }} catch (err) {{
        document.getElementById('users-table-body').innerHTML = `
          <tr><td colspan="7" class="px-4 py-8 text-center text-rose-400">Failed to load users (${{escapeHtml(err.message)}}).</td></tr>
        `;
      }}
    }}

    function renderUsers(users) {{
      const tbody = document.getElementById('users-table-body');
      if (!users.length) {{
        tbody.innerHTML = '<tr><td colspan="7" class="px-4 py-10 text-center text-zinc-500">No users match the current filters.</td></tr>';
        return;
      }}

      tbody.innerHTML = users.map(u => {{
        const safeName = escapeHtml(u.name || 'Unnamed');
        const safeEmail = escapeHtml(u.email || '');
        const safeUsername = escapeHtml(u.username || '—');
        const safeId = escapeHtml(u.id || '');
        const initial = escapeHtml(((u.name || u.email || '?').trim().charAt(0) || '?').toUpperCase());
        const imgUrl = safeImageUrl(u.picture);
        const avatar = imgUrl
          ? `<img src="${{escapeHtml(imgUrl)}}" alt="" class="w-8 h-8 rounded-full object-cover border border-surface-borderStrong shrink-0">`
          : `<div class="w-8 h-8 rounded-full bg-zinc-800 border border-surface-borderStrong text-zinc-300 text-xs font-semibold flex items-center justify-center shrink-0">${{initial}}</div>`;

        const providerLabel = u.auth_provider === 'google' ? 'Google' : 'Email';
        const providerCls = u.auth_provider === 'google'
          ? 'bg-zinc-800 text-zinc-200 border-surface-borderStrong'
          : 'bg-surface-subtle text-zinc-400 border-surface-border';

        return `
          <tr class="hover:bg-surface-hover/60 transition">
            <td class="px-4 py-3">
              <div class="flex items-center gap-3">
                ${{avatar}}
                <div class="min-w-0">
                  <p class="font-medium text-white text-xs truncate">${{safeName}}</p>
                  <p class="text-[11px] text-zinc-400 truncate">${{safeEmail}}</p>
                </div>
              </div>
            </td>
            <td class="px-4 py-3 font-mono text-[11px] text-zinc-300">@${{safeUsername}}</td>
            <td class="px-4 py-3">
              <span class="px-2 py-0.5 rounded text-[10px] font-medium border ${{providerCls}}">${{providerLabel}}</span>
            </td>
            <td class="px-4 py-3">
              <div class="flex items-center gap-1">
                ${{u.is_superuser ? '<span class="px-1.5 py-0.5 rounded text-[10px] bg-amber-500/10 text-amber-300 border border-amber-500/20 font-medium">Superuser</span>' : ''}}
                ${{u.is_staff ? '<span class="px-1.5 py-0.5 rounded text-[10px] bg-zinc-800 text-zinc-200 border border-surface-borderStrong font-medium">Staff</span>' : ''}}
                ${{!u.is_staff && !u.is_superuser ? '<span class="text-zinc-500 text-[11px]">Member</span>' : ''}}
              </div>
            </td>
            <td class="px-4 py-3">
              <span class="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[10px] font-medium ${{u.is_active ? 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20' : 'bg-rose-500/10 text-rose-400 border border-rose-500/20'}}">
                <span class="w-1.5 h-1.5 rounded-full ${{u.is_active ? 'bg-emerald-400' : 'bg-rose-400'}}"></span>
                <span>${{u.is_active ? 'Active' : 'Disabled'}}</span>
              </span>
            </td>
            <td class="px-4 py-3 text-[11px] text-zinc-400 tabular-nums whitespace-nowrap">
              ${{escapeHtml(u.created_at ? u.created_at.split('T')[0] : '—')}}
            </td>
            <td class="px-4 py-3 text-right whitespace-nowrap space-x-1">
              <button type="button" data-user-action="edit" data-id="${{safeId}}" class="px-2.5 py-1 rounded-md border border-surface-border bg-surface-subtle hover:bg-surface-hover text-zinc-200 text-[11px] font-medium transition">
                Edit
              </button>
              <button type="button" data-user-action="delete" data-id="${{safeId}}" data-email="${{safeEmail}}" class="px-2.5 py-1 rounded-md bg-rose-500/10 hover:bg-rose-500/20 text-rose-300 border border-rose-500/25 text-[11px] font-medium transition">
                Delete
              </button>
            </td>
          </tr>
        `;
      }}).join('');
    }}

    document.getElementById('users-table-body').addEventListener('click', (e) => {{
      const btn = e.target.closest('button[data-user-action]');
      if (!btn) return;
      const id = btn.dataset.id;
      if (btn.dataset.userAction === 'edit') {{
        openEditModal(id);
      }} else if (btn.dataset.userAction === 'delete') {{
        const email = btn.dataset.email || 'this user';
        openConfirmModal(
          'Delete user account',
          `Permanently delete ${{email}}? This cascades through PostgreSQL and removes all associated graph memories.`,
          'Delete Account',
          () => deleteUser(id)
        );
      }}
    }});

    function handleSearch() {{
      clearTimeout(searchTimeout);
      searchTimeout = setTimeout(loadUsers, 250);
    }}

    function openCreateUserModal() {{
      document.getElementById('create-user-form').reset();
      document.getElementById('create-verified').checked = true;
      document.getElementById('create-user-modal').classList.remove('hidden');
    }}

    function closeCreateUserModal() {{
      document.getElementById('create-user-modal').classList.add('hidden');
    }}

    async function submitCreateUser(e) {{
      e.preventDefault();
      const payload = {{
        email: document.getElementById('create-email').value.trim(),
        password: document.getElementById('create-password').value,
        name: document.getElementById('create-name').value.trim(),
        username: document.getElementById('create-username').value.trim(),
        auth_provider: 'local',
        verified_email: document.getElementById('create-verified').checked,
        is_staff: document.getElementById('create-staff').checked,
        is_active: true,
      }};
      try {{
        const res = await fetch('/api/auth/admin/users/', {{
          method: 'POST',
          headers: {{ 'Content-Type': 'application/json', 'X-CSRFToken': consoleCsrfToken }},
          body: JSON.stringify(payload),
        }});
        const data = await res.json().catch(() => ({{}}));
        if (!res.ok) {{
          showToast('Create failed: ' + (data.error || JSON.stringify(data)), 'error');
          return;
        }}
        closeCreateUserModal();
        showToast('User account created.', 'success');
        loadUsers();
      }} catch (err) {{
        showToast('Network error: ' + err.message, 'error');
      }}
    }}

    function openEditModal(userId) {{
      const user = currentUsers.find(u => u.id === userId);
      if (!user) return;
      document.getElementById('edit-user-id').value = user.id;
      document.getElementById('edit-email').value = user.email || '';
      document.getElementById('edit-name').value = user.name || '';
      document.getElementById('edit-username').value = user.username || '';
      document.getElementById('edit-picture').value = user.picture || '';
      document.getElementById('edit-is-active').checked = !!user.is_active;
      document.getElementById('edit-verified-email').checked = !!user.verified_email;
      document.getElementById('edit-is-staff').checked = !!user.is_staff;
      document.getElementById('edit-is-superuser').checked = !!user.is_superuser;
      document.getElementById('edit-user-modal').classList.remove('hidden');
    }}

    function closeEditModal() {{
      document.getElementById('edit-user-modal').classList.add('hidden');
    }}

    async function saveUserEdit(e) {{
      e.preventDefault();
      const userId = document.getElementById('edit-user-id').value;
      const payload = {{
        email: document.getElementById('edit-email').value.trim(),
        name: document.getElementById('edit-name').value.trim(),
        username: document.getElementById('edit-username').value.trim(),
        picture: document.getElementById('edit-picture').value.trim(),
        is_active: document.getElementById('edit-is-active').checked,
        verified_email: document.getElementById('edit-verified-email').checked,
        is_staff: document.getElementById('edit-is-staff').checked,
        is_superuser: document.getElementById('edit-is-superuser').checked,
      }};

      try {{
        const res = await fetch(`/api/auth/admin/users/${{encodeURIComponent(userId)}}/`, {{
          method: 'PATCH',
          headers: {{ 'Content-Type': 'application/json', 'X-CSRFToken': consoleCsrfToken }},
          body: JSON.stringify(payload),
        }});
        if (!res.ok) {{
          const err = await res.json().catch(() => ({{}}));
          showToast('Save failed: ' + JSON.stringify(err), 'error');
          return;
        }}
        closeEditModal();
        showToast('User updated.', 'success');
        loadUsers();
      }} catch (err) {{
        showToast('Network error: ' + err.message, 'error');
      }}
    }}

    async function deleteUser(userId) {{
      try {{
        const res = await fetch(`/api/auth/admin/users/${{encodeURIComponent(userId)}}/`, {{
          method: 'DELETE',
          headers: {{ 'X-CSRFToken': consoleCsrfToken }}
        }});
        if (!res.ok) throw new Error(`HTTP ${{res.status}}`);
        showToast('User deleted.', 'success');
        loadUsers();
      }} catch (err) {{
        showToast('Delete failed: ' + err.message, 'error');
      }}
    }}

    window.addEventListener('scroll', hideChartTooltip, {{ passive: true }});
    document.addEventListener('DOMContentLoaded', () => {{
      const initialHash = (location.hash || '').replace('#', '').toLowerCase();
      if (['users', 'analytics', 'reports', 'llm'].includes(initialHash)) {{
        switchTab(initialHash, false);
      }} else {{
        loadUsers();
      }}
    }});
  </script>
</body>
</html>"""
        return HttpResponse(html, content_type="text/html")

    def post(self, request):
        if request.POST.get("action") == "logout":
            request.session.flush()
            return redirect("/console/")

        expected_password = settings.CONSOLE_PASSWORD
        if not expected_password:
            return self._login_page(
                request,
                "Console password is not configured on the server.",
                status_code=503,
            )

        supplied_password = request.POST.get("password", "")
        if not supplied_password or not hmac.compare_digest(
            supplied_password.encode("utf-8"),
            expected_password.encode("utf-8"),
        ):
            return self._login_page(request, "Invalid password.", status_code=401)

        request.session.cycle_key()
        request.session[CONSOLE_SESSION_KEY] = True
        request.session.set_expiry(3600)
        return redirect("/console/")
