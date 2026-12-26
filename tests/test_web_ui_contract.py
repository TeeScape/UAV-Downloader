"""Static contract for the web UI: the CSP and DOM rules in AGENTS.md, and that the
front end only calls API routes the server actually has.

These read the served files directly, so a forbidden pattern fails here before a
browser silently ignores it in production."""
import re

import pytest

from uav_downloader.web import routes_admin, routes_core, routes_files, routes_get, routes_library, ui

HTML, JS, CSS = ui.HTML, ui.JS, ui.CSS
# Routes handled inline in server.py rather than through a route table.
INLINE_ROUTES = {'/api/library/upload', '/api/files/upload'}
TICKET_PREFIXES = ('/api/cover/', '/api/frame/', '/api/stream/', '/api/dl/')


def _server_routes():
    routes = set(routes_get.GET_ROUTES) | INLINE_ROUTES
    for module in (routes_core, routes_library, routes_admin, routes_files):
        routes |= set(module.POST_ROUTES)
    return routes


def test_html_has_no_inline_styles_scripts_or_handlers():
    assert not re.search(r'\sstyle\s*=', HTML, re.I), 'inline style= is blocked by CSP style-src'
    assert not re.search(r'\son[a-z]+\s*=', HTML, re.I), 'inline on*= handlers are blocked by CSP'
    for tag, body in re.findall(r'<script\b([^>]*)>(.*?)</script>', HTML, re.S | re.I):
        assert 'src=' in tag and not body.strip(), 'only external <script src> is allowed'
    assert not re.search(r'<style\b', HTML, re.I), '<style> blocks are blocked by CSP'


@pytest.mark.parametrize('source', ['html', 'js', 'css'])
def test_no_data_or_blob_image_sources(source):
    text = {'html': HTML, 'js': JS, 'css': CSS}[source]
    assert not re.search(r'''["'(]\s*(?:data|blob):''', text, re.I), 'img-src is self only'
    # Object URLs are fine for <a download>; never as an element's src.
    assert not re.search(r'\.src\s*=\s*URL\.createObjectURL', text)


@pytest.mark.parametrize('pattern', [
    r'\.innerHTML\b', r'\.outerHTML\b', r'insertAdjacentHTML', r'\beval\s*\(',
    r'\bnew\s+Function\s*\(', r'document\.write', r'setAttribute\(\s*["\']style["\']',
    r'setAttribute\(\s*["\']on[a-z]+["\']', r'set(?:Timeout|Interval)\(\s*["\'`]',
])
def test_js_avoids_html_injection_and_dynamic_code(pattern):
    assert not re.search(pattern, JS), pattern


def test_static_assets_are_referenced_without_query_or_fragment():
    refs = re.findall(r'''(?:href|src)\s*=\s*["'](/(?:app\.css|js/[^"']*))["']''', HTML)
    assert refs == ['/app.css'] + list(ui.JS_FILES)
    assert not re.search(r'''(?:href|src)\s*=\s*["']/(?:app\.css|js/)[^"']*[?#]''', HTML)


def test_script_modules_load_in_order_and_are_all_deferred():
    # The modules share one global scope, so index.html must load them in JS_ORDER, deferred
    # (deferred scripts run in document order), with core first and session (auto-connect) last.
    tags = re.findall(r'<script\b[^>]*>', HTML)
    assert tags == [f'<script src="/js/{name}.js" defer>' for name in ui.JS_ORDER]
    assert ui.JS_ORDER[0] == 'core' and ui.JS_ORDER[-1] == 'session'


@pytest.mark.parametrize('path', list(ui.JS_FILES))
def test_every_script_module_is_strict_and_nonempty(path):
    assert ui.JS_FILES[path].startswith('"use strict";\n')
    assert len(ui.JS_FILES[path].splitlines()) > 20


def test_browser_token_lifetime_is_one_year():
    assert 'AUTH_TTL_MS = 365 * 24 * 60 * 60 * 1000' in JS


def test_html_ids_are_unique():
    ids = re.findall(r'\bid="([^"]+)"', HTML)
    assert not sorted({i for i in ids if ids.count(i) > 1})


def _unguarded_lookups(html, js):
    """Ids the JS looks up that index.html (and the JS itself) never create, on a line
    without an ``if ($("id"))`` guard: those throw on a missing element."""
    html_ids = set(re.findall(r'\bid="([^"]+)"', html))
    made_in_js = set(re.findall(r'\.id\s*=\s*["\']([^"\']+)["\']', js))
    missing = set(re.findall(r'\$\("([^"]+)"\)', js)) - html_ids - made_in_js
    bad = set()
    for line in js.splitlines():
        for ident in missing:
            if f'$("{ident}")' in line and not re.search(r'if\s*\(\s*\$\("' + re.escape(ident) + r'"\)', line):
                bad.add(ident)
    return sorted(bad)


def test_every_element_the_js_looks_up_exists_or_is_guarded():
    assert _unguarded_lookups(HTML, JS) == []


def test_guard_check_catches_a_missing_element():
    js = 'if ($("gone")) $("gone").hidden = true;\n$("other").hidden = true;'
    assert _unguarded_lookups('<div id="x"></div>', js) == ['other']


def test_queue_dom_hooks_used_by_the_render_harness_exist():
    assert 'id="jobs"' in HTML
    assert re.search(r'function render\s*\(', JS)
    for name in ('details', 'summary'):
        assert f'"{name}"' in JS


def test_every_api_path_in_the_ui_has_a_server_route():
    routes = _server_routes()
    used = sorted(set(re.findall(r'''["'`](/api/[^"'`$]*)''', JS)))
    assert used, 'expected the UI to call the API'
    unknown = [p for p in used if p not in routes and not p.startswith(TICKET_PREFIXES)]
    assert not unknown, f'UI calls API paths with no route: {unknown}'


# Pictographs only: arrows and other typographic symbols used as text are fine.
_EMOJI = re.compile('[\U0001F300-\U0001FAFF\u2600-\u26FF\u2700-\u27BF\u2B50\u2B06\u2B07\u23F8\u23F9]')


@pytest.mark.parametrize('name,source', [('index.html', HTML), ('js/*.js', JS)])
def test_ui_has_no_emoji(name, source):
    # Icons are inline SVG built by icon() in js/core.js; emoji render differently per OS and break the look.
    found = sorted(set(_EMOJI.findall(source)))
    assert not found, f'emoji in {name}: {found}'


def test_every_icon_the_js_asks_for_is_defined():
    defined = set(re.findall(r'^  (\w+): \[', JS[JS.index('const ICONS'):JS.index('function icon(')], re.M))
    used = set(re.findall(r'\bicon(?:Btn)?\("(\w+)"', JS)) | set(re.findall(r'\bicon: "(\w+)"', JS))
    used |= set(re.findall(r'"(folder|film|file|image|box)"', JS))
    assert defined and used <= defined, f'icons used but not defined: {sorted(used - defined)}'


def test_css_uses_only_defined_design_tokens():
    # tokens.css is a generated subset: a new token in app.css needs scripts/build_ui_tokens.py.
    used = set(re.findall(r'var\((--[\w-]+)', CSS))
    defined = set(re.findall(r'(--[\w-]+)\s*:', CSS))
    assert used and not used - defined


def test_css_references_only_fonts_that_are_served():
    fonts = set(re.findall(r"url\('([^']+)'\)", CSS))
    assert fonts == set(ui.FONT_FILES)
    assert all(data[:4] == b'wOF2' for data in ui.FONT_FILES.values())


def test_every_view_has_a_heading_and_a_nav_button():
    tabs = re.findall(r'<button id="tab-([\w-]+)"', HTML)
    assert len(tabs) == 7
    assert len(re.findall(r'<div class="page-head">\s*<h1>', HTML)) == len(tabs)


def test_studio_panel_lives_beside_the_list_and_can_be_closed():
    # One Studio at a time, outside #lib-list, so a library refresh cannot wipe what is typed in it.
    before, after = HTML.split('id="lib-studio"')
    assert before.rindex('id="lib-list"') < before.rindex('</div>') and 'hidden' in after[:120]
    assert 'function closeStudio' in JS and '"Escape"' in JS
