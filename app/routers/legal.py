"""Dedicated legal, compliance, accessibility, and RFC 9116 /.well-known/security.txt routes.

Modeled after BespokeDB's compliance suite and tailored to VRPossible's self-hosted,
zero-telemetry, zero-CDN architecture. All pages are rendered with self-hosted CSS
and conform to WCAG 2.1 Level AA landmarks and contrast guidelines.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, PlainTextResponse

from app.services.legal_content import EFFECTIVE_DATE, LEGAL_PAGES

router = APIRouter(tags=["legal"])


def _render_legal_page(title: str, description: str, heading: str, body_html: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>VRPossible - {title}</title>
  <meta name="description" content="{description}" />
  <link rel="icon" type="image/png" href="/static/icon.png" />
  <style>
    :root {{
      color-scheme: dark;
      --brand-amber: #ffae00;
      --brand-amber-hover: #ffc43d;
      --bg-root: #0f0f12;
      --bg-surface: #18181d;
      --bg-elevated: #23232c;
      --border-subtle: #2e2e3b;
      --text-primary: #f2f2f6;
      --text-muted: #b0b0c2;
      --ok-green: #7ce38b;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      min-height: 100vh;
      background: var(--bg-root);
      color: var(--text-primary);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      line-height: 1.65;
      display: flex;
      flex-direction: column;
    }}
    .skip-link {{
      position: absolute;
      left: -9999px;
      top: 0;
      background: var(--brand-amber);
      color: #111;
      font-weight: 700;
      padding: 10px 16px;
      z-index: 100;
      text-decoration: none;
    }}
    .skip-link:focus {{
      left: 12px;
      top: 12px;
      border-radius: 6px;
    }}
    a {{ color: var(--brand-amber); }}
    a:hover {{ color: var(--brand-amber-hover); }}
    :focus-visible {{
      outline: 2px solid var(--brand-amber);
      outline-offset: 2px;
    }}
    header {{
      background: var(--bg-surface);
      border-bottom: 1px solid var(--border-subtle);
      padding: 14px 20px;
    }}
    .header-inner {{
      max-width: 860px;
      margin: 0 auto;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
    }}
    .brand {{
      display: inline-flex;
      align-items: center;
      gap: 10px;
      text-decoration: none;
      color: var(--text-primary);
      font-weight: 700;
      font-size: 16px;
    }}
    .brand img {{
      width: 28px;
      height: 28px;
      object-fit: contain;
    }}
    .back-btn {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 7px 14px;
      border-radius: 6px;
      background: var(--bg-elevated);
      border: 1px solid var(--border-subtle);
      color: var(--text-primary);
      text-decoration: none;
      font-size: 13px;
      font-weight: 600;
    }}
    .back-btn:hover {{
      border-color: var(--brand-amber);
      color: var(--brand-amber);
    }}
    main {{
      flex: 1;
      width: 100%;
      max-width: 860px;
      margin: 0 auto;
      padding: 28px 20px 44px;
    }}
    h1 {{
      margin: 0 0 6px;
      font-size: 30px;
      color: var(--brand-amber);
      line-height: 1.2;
    }}
    .effective-date {{
      margin: 0 0 22px;
      font-size: 13px;
      color: var(--text-muted);
    }}
    .card {{
      background: var(--bg-surface);
      border: 1px solid var(--border-subtle);
      border-radius: 10px;
      padding: 24px 28px;
    }}
    .card h2 {{
      margin: 24px 0 10px;
      font-size: 18px;
      color: var(--text-primary);
    }}
    .card h2:first-child {{
      margin-top: 0;
    }}
    .card p, .card li {{
      color: #d8d8e4;
      font-size: 14px;
    }}
    .card ul {{
      padding-left: 20px;
      margin: 8px 0 14px;
    }}
    .card li {{
      margin-bottom: 6px;
    }}
    code {{
      background: var(--bg-elevated);
      padding: 2px 6px;
      border-radius: 4px;
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 13px;
      color: var(--text-primary);
    }}
    .table-wrap {{
      overflow-x: auto;
      margin: 14px 0;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 13px;
    }}
    th, td {{
      text-align: left;
      padding: 10px 12px;
      border-bottom: 1px solid var(--border-subtle);
      vertical-align: top;
    }}
    th {{
      background: var(--bg-elevated);
      color: var(--text-primary);
      font-weight: 600;
    }}
    .badge {{
      display: inline-block;
      padding: 2px 8px;
      border-radius: 4px;
      font-size: 11px;
      font-weight: 700;
      background: rgba(124, 227, 139, 0.14);
      border: 1px solid var(--ok-green);
      color: var(--ok-green);
      white-space: nowrap;
    }}
    footer {{
      border-top: 1px solid var(--border-subtle);
      background: var(--bg-surface);
      padding: 16px 20px;
      font-size: 12px;
      color: var(--text-muted);
    }}
    .footer-inner {{
      max-width: 860px;
      margin: 0 auto;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
    }}
    .footer-nav {{
      display: flex;
      flex-wrap: wrap;
      gap: 14px;
    }}
    .footer-nav a {{
      color: var(--text-muted);
      text-decoration: none;
    }}
    .footer-nav a:hover {{
      color: var(--brand-amber);
      text-decoration: underline;
    }}
    @media (prefers-reduced-motion: reduce) {{
      *, *::before, *::after {{
        animation-duration: 0.01ms !important;
        transition-duration: 0.01ms !important;
      }}
    }}
  </style>
</head>
<body>
  <a href="#mainContent" class="skip-link">Skip to main content</a>
  <header>
    <div class="header-inner">
      <a href="/" class="brand">
        <img src="/static/icon.png" alt="VRPossible" />
        <span>VRPossible</span>
      </a>
      <a href="/" class="back-btn">&larr; Back to Player</a>
    </div>
  </header>
  <main id="mainContent" tabindex="-1">
    <h1>{heading}</h1>
    <p class="effective-date">Effective Date: {EFFECTIVE_DATE}</p>
    <article class="card">
      {body_html}
    </article>
  </main>
  <footer aria-label="Legal and Compliance">
    <div class="footer-inner">
      <span>VRPossible by BespokeDB &bull; Self-Hosted &bull; Zero Telemetry</span>
      <nav class="footer-nav" aria-label="Legal links">
        <a href="/privacy">Privacy Policy</a>
        <a href="/terms">Terms of Service</a>
        <a href="/cookie">Cookie Policy</a>
        <a href="/retention">Data Retention</a>
        <a href="/security">Security Policy</a>
        <a href="/accessibility">Accessibility</a>
      </nav>
    </div>
  </footer>
</body>
</html>
"""


@router.get("/.well-known/security.txt", response_class=PlainTextResponse)
async def well_known_security_txt(request: Request) -> PlainTextResponse:
    """RFC 9116 security.txt disclosure endpoint."""
    scheme = request.headers.get("x-forwarded-proto", request.url.scheme or "https").strip().lower()
    host = request.headers.get("host") or request.url.netloc or "localhost"
    body = (
        "Contact: mailto:security@bespokedb.cloud\n"
        "Expires: 2027-12-01T00:00:00.000Z\n"
        "Preferred-Languages: en\n"
        f"Canonical: {scheme}://{host}/.well-known/security.txt\n"
        f"Policy: {scheme}://{host}/security\n"
    )
    return PlainTextResponse(body, media_type="text/plain; charset=utf-8")


@router.get("/privacy", response_class=HTMLResponse)
@router.get("/privacy.html", response_class=HTMLResponse)
async def privacy_policy() -> HTMLResponse:
    page = LEGAL_PAGES["privacy"]
    return HTMLResponse(_render_legal_page(page["title"], page["description"], page["heading"], page["body_html"]))


@router.get("/terms", response_class=HTMLResponse)
@router.get("/terms.html", response_class=HTMLResponse)
async def terms_of_service() -> HTMLResponse:
    page = LEGAL_PAGES["terms"]
    return HTMLResponse(_render_legal_page(page["title"], page["description"], page["heading"], page["body_html"]))


@router.get("/accessibility", response_class=HTMLResponse)
@router.get("/accessibility.html", response_class=HTMLResponse)
async def accessibility_statement() -> HTMLResponse:
    page = LEGAL_PAGES["accessibility"]
    return HTMLResponse(_render_legal_page(page["title"], page["description"], page["heading"], page["body_html"]))


@router.get("/security", response_class=HTMLResponse)
@router.get("/security.html", response_class=HTMLResponse)
async def security_policy() -> HTMLResponse:
    page = LEGAL_PAGES["security"]
    return HTMLResponse(_render_legal_page(page["title"], page["description"], page["heading"], page["body_html"]))


@router.get("/cookie", response_class=HTMLResponse)
@router.get("/cookie.html", response_class=HTMLResponse)
async def cookie_policy() -> HTMLResponse:
    page = LEGAL_PAGES["cookie"]
    return HTMLResponse(_render_legal_page(page["title"], page["description"], page["heading"], page["body_html"]))


@router.get("/retention", response_class=HTMLResponse)
@router.get("/retention.html", response_class=HTMLResponse)
async def data_retention() -> HTMLResponse:
    page = LEGAL_PAGES["retention"]
    return HTMLResponse(_render_legal_page(page["title"], page["description"], page["heading"], page["body_html"]))
