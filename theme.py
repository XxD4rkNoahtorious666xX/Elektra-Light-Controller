"""ELC+ fargepalett – endre denne filen og start programmet på nytt.

Fargene gjelder skrivebordsprogrammet og webklienten. Ingen DMX-verdier,
WLED-farger, prosjektdata, egendefinerte knappfarger eller ikonfiler endres.
Fargene må oppgis i formatet '#RRGGBB'.
"""
from string import Template


# ════════════════════════════════════════════════════════════════════════
# HOVEDPALETT – start her. Beslektede nyanser beregnes under.
# ════════════════════════════════════════════════════════════════════════
BACKGROUND  = "#141619"
PANEL       = "#24282e"
INPUT       = "#1c2025"
BUTTON      = "#343b44"
NAV_BUTTON  = "#414e5e"
ACCENT      = "#65c9ff"
BORDER      = "#46515e"
TEXT        = "#edf3fa"
MUTED       = "#a5b2c2"

# Statusfarger – uavhengig av hovedpaletten, for tydelig betjening.
SUCCESS = "#28734e"         # Lagre / aktiv / på
SUCCESS_TEXT = "#80d6a3"    # Tilkoblet
WARNING = "#826334"         # Dev-mode, advarsel, blokkert
WARNING_TEXT = "#ffbd65"    # Varseltekst
DANGER = "#a83232"          # SLÅ AV ALT, stopp, slett
DANGER_TEXT = "#ff7777"     # Feilmelding
TAKEOVER = "#ff2020"        # Rød ramme ved takeover

# Kontrasttekst for fargede knapper og DMX-adressekart.
ON_COLOR = "#ffffff"
ON_LIGHT = "#101010"

# Lys/mørkt nettlesertema. Hvis du lager en lys hovedpalett, sett til "light".
COLOR_SCHEME = "dark"


def mix(a, b, amount):
    """Bland to hex-farger. amount=0 gir a og amount=1 gir b."""
    def rgb(c):
        if not isinstance(c,str) or len(c)!=7 or not c.startswith("#"):
            raise ValueError("Temaets farger må ha formatet #RRGGBB: "+str(c))
        return [int(c[i:i+2],16) for i in (1,3,5)]
    return "#"+"".join(f"{round(x+(y-x)*amount):02x}" for x,y in zip(rgb(a),rgb(b)))


# ════════════════════════════════════════════════════════════════════════
# AVLEDEDE NYANSER – kan også overstyres med egne hex-verdier.
# ════════════════════════════════════════════════════════════════════════
PANEL_ALT = mix(PANEL, BUTTON, .45)
DIALOG = mix(PANEL, BACKGROUND, .35)
CANVAS = mix(BACKGROUND, PANEL, .28)
PLOT_BACKGROUND = mix(BACKGROUND, PANEL, .5)
GRID = mix(PANEL, BORDER, .24)
GRAPH_GRID = mix(CANVAS, BORDER, .72)
FREE_TABLE = mix(PANEL, BORDER, .23)
DMX_FREE = mix(PANEL, BORDER, .64)
BUTTON_BORDER = mix(BUTTON, MUTED, .18)
BUTTON_HOVER = mix(BUTTON, ACCENT, .23)
BUTTON_PRESSED = mix(BUTTON, BACKGROUND, .28)
NAV_HOVER = mix(NAV_BUTTON, ACCENT, .32)
NAV_BORDER = mix(NAV_BUTTON, MUTED, .52)
DISABLED_BG = mix(BACKGROUND, PANEL, .78)
DISABLED_TEXT = mix(MUTED, BACKGROUND, .25)
DISABLED_BORDER = mix(BORDER, BACKGROUND, .45)
CHECK_BORDER = mix(BORDER, MUTED, .48)
CHECKED = mix(NAV_BUTTON, ACCENT, .75)
CHECKED_BORDER = mix(ACCENT, TEXT, .65)
HIGHLIGHT = mix(NAV_BUTTON, ACCENT, .26)
HIGHLIGHT_TEXT = TEXT
FOCUS = mix(ACCENT, TEXT, .17)
SLIDER_TRACK = mix(BORDER, ACCENT, .72)
SCROLL_BACKGROUND = mix(BACKGROUND, PANEL, .22)
SCROLL_HANDLE = mix(BORDER, ACCENT, .36)
TABLE_ALT = mix(PANEL, NAV_BUTTON, .26)
TABLE_HEADER = mix(PANEL, NAV_BUTTON, .55)
PROGRESS_BG = CANVAS
PROGRESS_ACCENT = ACCENT
DETAIL_TEXT = mix(TEXT, MUTED, .18)
DRAG_TEXT = DETAIL_TEXT
MAP_SELECTION = ON_COLOR
ACTIVE_BORDER = mix(SUCCESS, SUCCESS_TEXT, .35)
WARNING_SOFT = mix(WARNING_TEXT, TEXT, .30)
DANGER_SOFT = mix(DANGER_TEXT, TEXT, .18)
DANGER_BORDER = mix(DANGER, DANGER_TEXT, .32)
DANGER_HOVER = mix(DANGER, BACKGROUND, .28)
BLACKOUT_BORDER = mix(DANGER, PANEL, .55)
SIMULATION_TEXT = mix(ACCENT, TEXT, .25)

# DMX-adressekart: fargene skiller forskjellige armaturer, ikke lysfarger.
DMX_ADDRESS_COLORS = (
    "#286b80", "#76549f", "#31754f", "#925d2c", "#91456c", "#3b5fa7",
    "#697530", "#934c40", "#3b7480", "#62538f", "#497661", "#865b49",
)
DMX_CONFLICT = DANGER
DMX_TEXT_ON_OWNER = ON_COLOR

# Webklient – følger hovedpaletten. Layout, autorisering og API er uendret.
WEB_BACKGROUND = mix(BACKGROUND, ON_LIGHT, .18)
WEB_PANEL = DIALOG
WEB_LINE = BORDER
WEB_BUTTON = NAV_BUTTON
WEB_HEADING = DETAIL_TEXT
WEB_BUTTON_BORDER = ON_COLOR + "26"
WEB_SHADOW = ON_LIGHT + "33"
WEB_ACTIVE = SUCCESS
WEB_ACTIVE_BORDER = SUCCESS_TEXT
WEB_BLOCKED = WARNING
WEB_MESSAGE = WARNING_SOFT


def css(template):
    """Erstatt $FARGENAVN i QSS/CSS med verdien fra denne filen."""
    return Template(template).substitute({k:v for k,v in globals().items()
                                         if k.isupper() and isinstance(v,str)})
