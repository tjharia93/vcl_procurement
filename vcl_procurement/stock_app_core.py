"""VCL Stock: the phone app people install from Chrome (a web app, not an APK). Pure Python.

The app is a launcher at /stock-app (/stock is already taken by another app's reel page). Its manifest's scope is the whole site, so the pages it opens
(/scan, /receive, the Desk pages /app/ink-room-count and /app/ink-scan) stay inside the installed
app window. This module decides which tiles a user sees and builds the manifest; stock_app.py
reads the site and serves the files.
"""
from .container_receive_core import RECEIVE_ROLES

APP_NAME = 'VCL Stock'
THEME = '#2B3990'
BACKGROUND = '#F4F6FA'
START = '/stock-app'
ICONS = '/assets/vcl_procurement/images/stock/'

# Desk pages: shown only to a System User whose roles meet the Page's own roles.
INK_SCAN_PAGE = 'ink-scan'
INK_COUNT_PAGE = 'ink-room-count'

TILES = (
    dict(key='scan', label='Scan', note='Scan a tin, reel or bundle label'),
    dict(key='receive', label='Receive', note='Tick containers in against a purchase order'),
    dict(key='count', label='Ink Room count', note='Register and tick tins in the Ink Room'),
    dict(key='weigh', label='Computer paper', note='Weigh finished cartons into Finished Goods'),
)

# production_log's stores receiving lets these roles weigh (production_floor/stores.py FLOOR_ROLES).
WEIGH_ROLES = {'VCL Production User', 'VCL Production Manager', 'Stock User', 'Stock Manager', 'System Manager'}


def _page_ok(page, roles, page_roles, desk):
    """A Desk page opens for a System User holding one of its roles. A missing page is None."""
    if page not in page_roles:
        return False
    return bool(desk) and bool(set(roles) & set(page_roles[page] or ()))


def tile_url(key, roles, page_roles, desk, weigh=False):
    """Where a tile goes for this user, or None when they can't use it.

    roles: the user's roles. page_roles: {page name: [roles]} for the Desk pages that exist on the
    site. desk: True for a System User. weigh: True when production_log (which owns computer
    paper weighing) is installed. Scan prefers the Desk ink scan page once it exists and the
    user may open it, else the /scan look-up, which every signed-in user may use.
    """
    roles = set(roles or ())
    if key == 'scan':
        return '/app/' + INK_SCAN_PAGE if _page_ok(INK_SCAN_PAGE, roles, page_roles, desk) else '/scan'
    if key == 'receive':
        return '/receive' if roles & RECEIVE_ROLES else None
    if key == 'count':
        return '/app/' + INK_COUNT_PAGE if _page_ok(INK_COUNT_PAGE, roles, page_roles, desk) else None
    if key == 'weigh':
        return '/weigh' if weigh and roles & WEIGH_ROLES else None
    return None


def tiles(roles, page_roles, desk, weigh=False):
    """The launcher's tiles for this user, in order, each with its url."""
    out = []
    for t in TILES:
        url = tile_url(t['key'], roles, page_roles, desk, weigh)
        if url:
            out.append(dict(t, url=url))
    return out


def go_target(key, roles, page_roles, desk, weigh=False):
    """/stock-app?go=<key> (home-screen shortcuts): the tile's url, or the launcher when not allowed."""
    return tile_url(key, roles, page_roles, desk, weigh) if key in {t['key'] for t in TILES} else None


def manifest():
    """The web app manifest. Scope is the whole site so Desk and the www pages stay in the app."""
    icon = lambda size, purpose: dict(src=f'{ICONS}icon-{size}{"-maskable" if purpose == "maskable" else ""}.png',
                                      sizes=f'{size}x{size}', type='image/png', purpose=purpose)
    return dict(
        id=START,
        name=APP_NAME,
        short_name=APP_NAME,
        description='Scan, receive and count stock at Vimit Converters.',
        start_url=START + '?source=app',
        scope='/',
        display='standalone',
        orientation='portrait',
        theme_color=THEME,
        background_color=BACKGROUND,
        icons=[icon(192, 'any'), icon(512, 'any'), icon(192, 'maskable'), icon(512, 'maskable')],
        shortcuts=[dict(name=t['label'], short_name=t['label'], description=t['note'],
                        url=f'{START}?go={t["key"]}',
                        icons=[dict(src=f'{ICONS}icon-192.png', sizes='192x192', type='image/png')])
                   for t in TILES],
    )
