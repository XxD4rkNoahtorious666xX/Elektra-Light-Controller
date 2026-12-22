"""Native Qt ELC+ pages."""
import theme
from storage import *
from html import escape
from PySide6 import QtWidgets as W, QtGui as G, QtCore as C
from PySide6.QtCore import Qt, QEvent, QRect, QSize
from ui import widgets as q
from ui.widgets import messagebox, colorchooser, filedialog
from engine import EngineMixin
from artnet import ArtNetOutput, default_artnet_config, load_artnet_config
from ipaddress import IPv4Address
from simulation import SimDMXOutput, SimWLEDOutput
from ui.fixtures import FixturePages
from ui.control import ControlPages
from ui.scenes import SceneSequencePages
from ui.effects import EffectPages
from ui.macros import MacroPages
from ui.monitor import MonitorPages
from ui.settings import SettingsPages
from ui.import_export import ImportExportPages
from ui.connections import ConnectionPages
from ui.room_plan import RoomPlanPages
from ui.modern import StatusStrip, PanelTile, icon
from ui.player import PlayerArtwork, PlayerTimeline, timeline_state, mode_icon, stop_icon, PlayerFlip, player_identity
from ui.polish import PageTransition, ActivityLayers, activity_layers, animations


DMX_PROFILE_NAV = 'DMX-profiler'
PAGE_DISPLAY_NAMES = {
    'Armaturmodeller': DMX_PROFILE_NAV,
    'Opprett armaturmodell': 'Opprett DMX-profil',
    'Rediger armaturmodell': 'Rediger DMX-profil',
    'Gjenopprett modellkoblinger': 'Gjenopprett DMX-profilkoblinger',
}


class _PlayerText(W.QLabel):
    """A bounded text slot: changes to text never resize the player."""
    def __init__(self, parent, size, color, bold=False, lines=1):
        super().__init__(parent)
        self._full_text = ''
        self._lines = lines
        self._color=color
        self._old_text='';self._old_color=color;self._phase=1.
        self.text_animation=C.QVariantAnimation(self)
        self.text_animation.setDuration(220)
        self.text_animation.setStartValue(0.);self.text_animation.setEndValue(1.)
        self.text_animation.setEasingCurve(C.QEasingCurve.Type.OutCubic)
        self.text_animation.valueChanged.connect(self._animate_text)
        self.text_animation.finished.connect(self.reset_transition)
        font = G.QFont('Arial')
        font.setPixelSize(size)
        font.setBold(bold)
        self.setFont(font)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.setSizePolicy(W.QSizePolicy.Policy.Ignored, W.QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0)
        self.setFixedHeight(self.fontMetrics().lineSpacing()*lines + 2)
        self.set_color(color)

    def set_color(self, color):
        self._color=color
        self.setStyleSheet(f'color:{color}; background:transparent; border:0; padding:0;')

    def set_full_text(self, value, animate=False):
        value = str(value)
        if value == self._full_text:
            return
        previous=self.text()
        previous_color=self._color
        old_value=self._full_text
        self.reset_transition()
        self._full_text = value
        # The complete text is available even for very long model warnings.
        self.setToolTip('<p>'+escape(value).replace('\n','<br>')+'</p>' if value else '')
        self._render()
        if animate and previous!=self.text() and (old_value or value) and self.isVisible() and getattr(theme,'UI_ANIMATIONS',True):
            self._old_text=previous;self._old_color=previous_color
            self._phase=0.;self.text_animation.start();self.update()

    def _animate_text(self,value):
        self._phase=float(value);self.update()

    def reset_transition(self):
        self.text_animation.stop()
        self._phase=1.;self._old_text=''
        self.update()

    def paintEvent(self,event):
        if self._phase>=1.:
            super().paintEvent(event);return
        # Independent, clipped cross-slide inside the reserved text slot.
        p=G.QPainter(self);p.setRenderHint(G.QPainter.RenderHint.TextAntialiasing)
        p.setClipRect(self.contentsRect());p.setFont(self.font())
        rect=C.QRectF(self.contentsRect());flags=int(Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter)
        shift=min(12.,rect.height()*.65);t=self._phase
        p.setOpacity(1.-t);p.setPen(G.QColor(self._old_color));p.drawText(rect.translated(0,-shift*t),flags,self._old_text)
        p.setOpacity(t);p.setPen(G.QColor(self._color));p.drawText(rect.translated(0,shift*(1.-t)),flags,self.text())
        p.end()

    def hideEvent(self,event):
        self.reset_transition();super().hideEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._render()

    def _render(self):
        width = max(0, self.contentsRect().width()-2)
        fm = self.fontMetrics()
        elide = lambda text: fm.elidedText(text, Qt.TextElideMode.ElideRight, width)
        value = self._full_text
        if self._lines == 1:
            shown = elide(value.replace('\n',' '))
        elif '\n' in value:
            # Keep a model warning on its own line so it remains recognisable.
            first, rest = value.split('\n', 1)
            shown = elide(first)+'\n'+elide(rest.replace('\n',' '))
        elif fm.horizontalAdvance(value) <= width:
            shown = value
        else:
            # Fit one line, then elide the remaining text to the second line.
            lo, hi = 0, len(value)
            while lo < hi:
                mid = (lo+hi+1)//2
                if fm.horizontalAdvance(value[:mid]) <= width:
                    lo = mid
                else:
                    hi = mid-1
            cut = lo
            space = value.rfind(' ', 0, cut+1)
            if space > 0 and space >= cut//2:
                cut = space
            shown = value[:cut].rstrip()+'\n'+elide(value[cut:].lstrip())
        if self.text() != shown:
            self.setText(shown)


class _SidebarStatus(q.Label):
    """Bounded sidebar status. Full messages remain available on hover."""
    def __init__(self,parent,lines=2,**opts):
        self._lines=lines
        self._full_text=''
        super().__init__(parent,**opts)
        self.setWordWrap(False)
        self.setSizePolicy(W.QSizePolicy.Policy.Ignored,W.QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0)
        self.setFixedHeight(self.fontMetrics().lineSpacing()*lines+6)
        self._render()

    def configure(self,**opts):
        if 'text' in opts:
            self._full_text=str(opts.pop('text'))
            self.setToolTip('<p>'+escape(self._full_text).replace('\n','<br>')+'</p>' if self._full_text else '')
        super().configure(**opts)
        self._render()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self._render()

    def _render(self):
        width=max(1,min(185,self.contentsRect().width()-4))
        fm=self.fontMetrics()
        elide=lambda t:fm.elidedText(t,Qt.TextElideMode.ElideRight,width)
        lines=self._full_text.splitlines()
        if len(lines)==1:
            # Let a single long transport error use a few lines, but never
            # allow it to increase the window's minimum height.
            rest=lines[0]
            lines=[]
            while rest and len(lines)<self._lines-1 and fm.horizontalAdvance(rest)>width:
                lo,hi=1,len(rest)
                while lo<hi:
                    mid=(lo+hi+1)//2
                    if fm.horizontalAdvance(rest[:mid])<=width: lo=mid
                    else: hi=mid-1
                cut=rest.rfind(' ',0,lo+1)
                if cut<=0: cut=lo
                lines.append(elide(rest[:cut]))
                rest=rest[cut:].lstrip()
            lines.append(rest)
        if len(lines)>self._lines:
            lines=lines[:self._lines-1]+[' '.join(lines[self._lines-1:])]
        shown='\n'.join(elide(line) for line in lines)
        if self.text()!=shown:
            self.setText(shown)




class MainWindow(EngineMixin, FixturePages, ControlPages, SceneSequencePages, EffectPages, MacroPages, MonitorPages, SettingsPages, ImportExportPages, ConnectionPages, RoomPlanPages, q.Window):
    def __init__(self):
        super().__init__(); self.title('ELC+ · PySide6' + (' · SIMULERING' if SIMULATE else '')); self.geometry('1200x800'); self.minsize(850,600)
        # Content must scroll instead of enlarging the top-level window.
        self.layout().setSizeConstraint(W.QLayout.SizeConstraint.SetNoConstraint)
        self._window_bounds_enabled=False; self._window_fit_pending=False; self._window_fit_running=False
        self._bounds_screen=None
        self.sequence_takeover=None; self.preset_flash={}; self.flash_keys={}; self.flash_serial=0; self.playback=None; self.play_status=None; self.flashes={}; self.dev_mode=False; self.data=load(); self.expanded_sections=set(); self.states={}; self.frames={u:bytearray(512) for u in range(1,9)}; self.selected=set(); self.monitor=None; self.monitor_window=None; self.external_monitor=None; self.external_universe=None; self.last=time.monotonic()
        self.player_source=('manual','Manuelt lysoppsett','Ingen scene eller sekvens valgt')
        self.player_card=None; self.player_cache={}
        self._motor_ticks=0; self._panel_tiles=[]; self._takeover_tile_run=None
        self._nav_buttons={}; self._nav_active=None
        self.fixture_inspector=None;self.inspector_bindings=[];self.inspector_wled=[]
        self.api_server=None; self.api_error=''; self.api_status_cache=None; self.api_flash_cards={}
        try: self.api_config=load_config(API_CONFIG)
        except Exception as e:
            self.api_config=default_config(); self.api_error='Ugyldig API-konfigurasjon: '+str(e)
        self.web_server=None; self.web_error=''; self.web_press_versions={}; self.web_qr_prefill_supported=False
        try: self.web_config=load_web_config(WEB_CONFIG)
        except Exception as e:
            self.web_config=default_web_config(); self.web_error='Ugyldig webkonfigurasjon: '+str(e)
        self.artnet_output=None; self.artnet_error=''
        try: self.artnet_config=load_artnet_config(ARTNET_CONFIG)
        except Exception as e:
            self.artnet_config=default_artnet_config(); self.artnet_error='Ugyldig Art-Net-konfigurasjon: '+str(e)
        self.wled_workers={}; self.wled_card_updates=[]; self.wled_status_time=0
        # Set base state before cards and workers start. WLED's desired off
        # state is retained until the device has been identity-verified.
        self.initialize_startup_off()
        self.sync_wled_workers()
        self.update_wled()
        self.takeover_border=q.Frame(self,fg_color='transparent',corner_radius=0); self.takeover_border.pack(fill='both',expand=True)
        self.window_content=q.Frame(self.takeover_border,fg_color=theme.BACKGROUND,corner_radius=0); self.window_content.pack(fill='both',expand=True,padx=5,pady=5)
        # Vertical outer shell: sidebar + page above a truly full-width status strip.
        self.status_frame=q.Frame(self.window_content,fg_color=theme.PANEL,corner_radius=6,height=35)
        self.status_frame.pack(side='bottom',fill='x',padx=8,pady=(0,4))
        self.status_strip=StatusStrip(self.status_frame,self)
        self.status_frame.layout().addWidget(self.status_strip,0,0)
        self.workspace=q.Frame(self.window_content,fg_color='transparent')
        self.workspace.pack(fill='both',expand=True)
        self.nav=q.Frame(self.workspace,width=198,fg_color=theme.PANEL,corner_radius=9); self.nav.pack(side='left',fill='y',padx=(8,4),pady=(8,4))
        brand=q.Frame(self.nav,fg_color='transparent');brand.pack(fill='x',padx=10,pady=(14,9))
        logo=q.Label(brand,text='',width=34,height=34)
        logo_path=os.path.join(getattr(sys,'_MEIPASS',str(PROJECT_DIR)),'ELC+.ico')
        pix=G.QIcon(logo_path).pixmap(32,32)
        if not pix.isNull(): logo.setPixmap(pix)
        else: logo.setPixmap(icon('bolt',theme.ACCENT,32).pixmap(32,32))
        logo.pack(side='left',padx=(0,7))
        brand_text=q.Frame(brand,fg_color='transparent');brand_text.pack(side='left',fill='x',expand=True)
        q.Label(brand_text,text='ELC+',font=('Arial',24,'bold'),anchor='w').pack(fill='x')
        q.Label(brand_text,text='LIGHT CONTROLLER',font=('Arial',10,'bold'),text_color=theme.MUTED,anchor='w').pack(fill='x')
        self.nav_items=q.ScrollFrame(self.nav,width=190,height=60,fg_color='transparent')
        self.rebuild_nav()
        self.blackout_button=self.btn(self.nav,'SLÅ AV ALT',self.zero,fg_color=theme.DANGER,height=46,font=('Arial',16,'bold'))
        self.blackout_button.pack_forget();self.blackout_button.pack(side='bottom',fill='x',padx=8,pady=8)
        # The engine's legacy status callbacks remain available for compatibility.
        # Their full messages are read by diagnostics; these widgets do not take space.
        self.dmx_status=_SidebarStatus(self.nav,lines=3,text='Kobler til uDMX ...')
        self.api_nav_status=_SidebarStatus(self.nav,lines=2,text='API av',text_color=theme.MUTED)
        self.takeover_status=_SidebarStatus(self.nav,lines=3,text='',fg_color=theme.DANGER,text_color=theme.ON_COLOR,corner_radius=6)
        self.takeover_stop=q.Button(self.nav,text='Stopp Takeover-sekvens',command=self.stop_sequence_takeover,fg_color=theme.WARNING)
        self.nav_items.pack(fill='both',expand=True,padx=2,pady=4)
        self.bind_class('ElektraSliderWheel', '<MouseWheel>', self.scroll_slider_wheel)
        self.bind_class('ElektraSliderWheel', '<Button-4>', self.scroll_slider_wheel)
        self.bind_class('ElektraSliderWheel', '<Button-5>', self.scroll_slider_wheel)
        self.bind_all('<ButtonRelease-1>',self.release_flashes,add='+'); self.bind_all('<KeyPress>',self.flash_key_press,add='+'); self.bind_all('<KeyRelease>',self.flash_key_release,add='+'); self.bind('<FocusOut>',self.check_flash_focus,add='+'); self.body=q.Frame(self.workspace); self.body.pack(side='left',fill='both',expand=True,padx=(4,8),pady=(8,4)); self.body.bind('<Configure>',lambda e:self.position_fixture_inspector(),add='+'); self.control()

        BASE_DIR = getattr(sys, "_MEIPASS", str(PROJECT_DIR))
        self.iconbitmap(os.path.join(BASE_DIR, "ELC+.ico"))

        self.title('ELC+ · PySide6' + (' · SIMULERING' if SIMULATE else ''))
        self.geometry('1200x800')
        self.minsize(850,600)
        self.dmx_output = SimDMXOutput(hz=25) if SIMULATE else DMXOutput(hz=25)
        self.closing = False
        self.protocol('WM_DELETE_WINDOW', self.close_app)
        # Never start the USB worker with its default zero-filled buffer.
        # The Art-Net starter likewise publishes self.frames before start().
        self.dmx_output.publish(self.frames[1])
        self.dmx_output.start()
        if self.artnet_config['enabled']:
            try: self.start_artnet_output()
            except Exception as e: self.artnet_error=str(e)
        if self.api_config["enabled"] and not SIMULATE:
            try: self.start_api_server()
            except Exception as e: self.api_error=str(e)
        if self.web_config['enabled'] and not SIMULATE:
            try: self.start_web_server()
            except Exception as e: self.web_error=str(e)
        self.status_strip.start()
        self.after(25,self.tick)
        self.after(100,self.channel_ui_tick)


    def show_fitted(self):
        """Open in windowed mode inside the monitor's usable desktop area."""
        self._window_bounds_enabled=True
        screen=self.screen()
        if screen is not None:
            area=screen.availableGeometry()
            # Before showing the native frame, allow extra room for its titlebar.
            self.setMinimumSize(min(850,max(1,area.width()-24)),min(600,max(1,area.height()-64)))
            self.resize(min(1200,max(1,area.width()-24)),min(800,max(1,area.height()-64)))
        self.show()
        handle=self.windowHandle()
        if handle is not None:
            handle.screenChanged.connect(self._window_screen_changed)
        self._window_screen_changed(self.screen())
        self._fit_window_to_screen()

    def _window_screen_changed(self,screen):
        old=self._bounds_screen
        if old is not None and old is not screen:
            try: old.availableGeometryChanged.disconnect(self._schedule_window_fit)
            except (RuntimeError,TypeError): pass
        if screen is not None and old is not screen:
            screen.availableGeometryChanged.connect(self._schedule_window_fit)
        self._bounds_screen=screen
        self._schedule_window_fit()

    def _schedule_window_fit(self,*_):
        if not getattr(self,'_window_bounds_enabled',False) or self._window_fit_pending or self._window_fit_running:
            return
        self._window_fit_pending=True
        def fit():
            self._window_fit_pending=False
            self._fit_window_to_screen()
        self.after(0,fit)

    def _fit_window_to_screen(self,available=None):
        """Constrain the entire decorated window, not just its Qt client area."""
        if self.isMaximized() or self.isFullScreen() or self.isMinimized():
            return
        screen=self.screen()
        if available is None:
            if screen is None: return
            available=screen.availableGeometry()
        area=QRect(available).adjusted(4,4,-4,-4)
        if area.width()<1 or area.height()<1: return
        self._window_fit_running=True
        try:
            frame=self.frameGeometry()
            frame_w=max(0,frame.width()-self.width())
            frame_h=max(0,frame.height()-self.height())
            max_w=max(1,area.width()-frame_w)
            max_h=max(1,area.height()-frame_h)
            self.setMinimumSize(min(850,max_w),min(600,max_h))
            width=min(self.width(),max_w)
            height=min(self.height(),max_h)
            if (width,height)!=(self.width(),self.height()):
                self.resize(width,height)
            # QWidget.move uses the top-left of the top-level frame.
            x=max(area.left(),min(frame.left(),area.right()-width-frame_w+1))
            y=max(area.top(),min(frame.top(),area.bottom()-height-frame_h+1))
            if (x,y)!=(frame.left(),frame.top()):
                self.move(x,y)
        finally:
            self._window_fit_running=False

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self._schedule_window_fit()

    def changeEvent(self,event):
        super().changeEvent(event)
        if event.type()==QEvent.Type.WindowStateChange:
            self._schedule_window_fit()


    def start_artnet_output(self):
        if SIMULATE and not IPv4Address(self.artnet_config['host']).is_loopback:
            raise ValueError('I simulering tillates kun lokal Art-Net-mottaker (127.0.0.1).')
        self.stop_artnet_output()
        output=ArtNetOutput(self.artnet_config)
        output.publish(self.frames)
        output.start()
        self.artnet_output=output
        self.artnet_error=''

    def stop_artnet_output(self,blackout=False):
        output=self.artnet_output
        self.artnet_output=None
        if output is not None:
            output.stop(blackout=blackout)
            output.join(timeout=.3)

    def close_app(self):
        self.stop_effect_test()
        if self.closing: return
        self.closing = True
        self.stop_web_server(stop_sequences=False)
        self.stop_api_server(stop_sequences=False)
        self.release_flashes()
        self.stop_playback()
        self.stop_artnet_output(blackout=True)
        self.dmx_output.stop()
        for worker in self.wled_workers.values(): worker.stop()
        self.dmx_status.configure(text='Stopper DMX ...')
        self.status_strip.refresh()
        self.wait_for_dmx()


    def wait_for_dmx(self):
        if self.dmx_output.is_alive():
            self.after(50, self.wait_for_dmx)
        else:
            self.destroy()


    def rebuild_nav(self):
        for w in self.nav_items.winfo_children(): w.destroy()
        self._nav_buttons={}
        groups=[('BETJENING',[
            ('Lysstyring','sliders',self.control),
            ('Scener','scene',self.scenes_page),('Sekvenser','play',self.show_page),('Armaturplan','map',self.room_plan_page)])]
        if self.dev_mode:
            groups += [('OPPSETT',[
                ('Makroer','macro',self.presets_page),('Bevegelseseffekter','motion',lambda:self.effects_page('Bevegelse')),
                ('Lyseffekter','light',lambda:self.effects_page('Lys')),('Armaturer','light',self.fixtures),
                (DMX_PROFILE_NAV,'sliders',self.models)]),
                ('SYSTEM',[
                ('Tilkoblinger','network',self.connections_page),('DMX-adresser','grid',self.dmx_addresses),
                ('Kanalstyring','sliders',self.channel_page),('DMX Monitor','monitor',self.monitor_page),
                ('Import / eksport','layers',self.import_export_page),
                ('Innstillinger','settings',self.settings)])]
        for group,items in groups:
            q.Label(self.nav_items,text=group,font=('Arial',10,'bold'),text_color=theme.MUTED,anchor='w').pack(fill='x',padx=12,pady=(10,3))
            for name,kind,fn in items:
                b=q.Button(self.nav_items,text=name,command=fn,height=37,font=('Arial',13,'bold'),
                           fg_color=theme.CANVAS,hover_color=theme.NAV_HOVER,border_width=1,border_color=theme.CANVAS,anchor='w')
                b.setIconSize(QSize(18,18))
                b.pack(fill='x',padx=6,pady=2)
                self._nav_buttons[name]=(b,kind)
        dev=q.Button(self.nav_items,text='Deaktiver Dev-mode' if self.dev_mode else 'Aktiver Dev-mode',
                     command=self.toggle_dev,height=35,font=('Arial',12,'bold'),fg_color=theme.WARNING if self.dev_mode else theme.BUTTON,anchor='w')
        dev.setIcon(icon('dev',theme.ON_COLOR if self.dev_mode else theme.MUTED,17))
        dev.pack(fill='x',padx=6,pady=(14,6))
        self._nav_active=None
        self.update_nav_highlight(getattr(self,'current_page','Lysstyring'))
        self.status_strip.update_mode()

    def update_nav_highlight(self,title):
        # Editors and subordinate pages retain the parent area's selection.
        name=title if title in self._nav_buttons else None
        if name is None:
            t=title.lower()
            if 'modell' in t or 'dmx-profil' in t: name=DMX_PROFILE_NAV
            elif 'armatur' in t or 'synlighet –' in t: name='Armaturer'
            elif 'sekvens' in t: name='Sekvenser'
            elif 'scene' in t: name='Scener'
            elif 'bevegelseseffekt' in t: name='Bevegelseseffekter'
            elif 'lyseffekt' in t: name='Lyseffekter'
            elif 'makro' in t: name='Makroer'
            else: name=self._nav_active
        if name not in self._nav_buttons: name='Lysstyring'
        if name==self._nav_active: return
        self._nav_active=name
        for key,(button,kind) in self._nav_buttons.items():
            active=key==name
            button.configure(fg_color=theme.NAV_BUTTON if active else theme.CANVAS,
                             text_color=theme.TEXT if active else theme.MUTED,
                             border_color=theme.ACCENT if active else theme.CANVAS)
            button.setIcon(icon(kind,theme.ACCENT if active else theme.MUTED,18))

    def tick(self):
        if getattr(self,'closing',False): return
        super().tick()
        self._motor_ticks+=1

    def start_sequence_takeover(self,b,raise_errors=False):
        # Retain a reference only for the visual active-card marker; no playback change.
        ok=super().start_sequence_takeover(b,raise_errors=raise_errors)
        if ok: self._takeover_tile_run=(self.sequence_takeover,copy.deepcopy(b))
        return ok

    def panel_tile(self,card,title,fn,kind,subtitle,accent=None,definition=None):
        tile=PanelTile(card,title,fn,kind,accent,subtitle)
        tile.pack(fill='x',padx=5,pady=5)
        self._panel_tiles.append((tile,kind,definition))
        return tile

    def refresh_panel_tiles(self):
        takeover=self.sequence_takeover
        if takeover is None: self._takeover_tile_run=None
        if not self._panel_tiles: return
        base=getattr(self,'player_source',('manual','',''))
        run=self._takeover_tile_run
        takeover_definition=run[1] if run and run[0] is takeover and takeover is not None else None
        normal=self.playback['button'] if self.playback else None
        flashes=list(self.preset_flash.values())
        for tile,kind,definition in self._panel_tiles:
            if not tile.winfo_exists(): continue
            text='';color=theme.SUCCESS_TEXT
            if kind=='scene' and takeover is None and base[:2]==('scene',definition):
                text='AKTIV'
            elif kind=='sequence' and definition==normal:
                text='I BAKGRUNN' if takeover is not None else 'SPILLER'
                if takeover is not None: color=theme.WARNING_TEXT
            elif kind=='takeover' and definition==takeover_definition:
                text='TAKEOVER AKTIV';color=theme.DANGER_SOFT
            elif kind=='macro' and takeover is None and base[0]=='preset':
                preset=self.data['presets'].get(definition.get('preset'),{})
                if base[1]==preset.get('name') and sum(v.get('name')==base[1] for v in self.data['presets'].values())==1:
                    text='SIST AKTIVERT'
            elif kind=='flash':
                alias=str(definition.get('api_name','')).casefold()
                active=any(f.get('button') is tile or (alias and str(f.get('api_name','')).casefold()==alias) for f in flashes)
                if active:
                    text='BLOKKERT' if takeover is not None else 'FLASH AKTIV'
                    if takeover is not None: color=theme.WARNING_TEXT
            tile.set_activity(text,color)

    def toggle_dev(self):
        self.dev_mode=not self.dev_mode
        if not self.dev_mode: self.close_monitor_window()
        self.rebuild_nav(); self.control()


    def compact_grid(self,p,transparent=False):
        grid=q.Frame(p,fg_color='transparent'); grid.pack(fill='x',pady=8)
        cards=[]
        def reflow(event=None):
            cols=max(1,grid.winfo_width()//220)
            for i,card in enumerate(cards):
                card.grid(row=i//cols,column=i%cols,sticky='nw',padx=5,pady=5)
        grid.bind('<Configure>',reflow,add='+')
        def add_card():
            card=q.Frame(grid,width=210,fg_color='transparent' if transparent else theme.PANEL)
            cards.append(card); reflow(); return card
        return add_card


    def panel_indices(self,collection,index):
        if collection=='scenes':
            names=list(self.data['scenes'])
            if not 0<=index<len(names): return []
            fid=scene_folder_id(self.data,names[index])
            return [i for i,name in enumerate(names) if scene_folder_id(self.data,name)==fid]
        if collection!='show_buttons':
            return list(range(len(self.data[collection])))
        buttons=self.data['show_buttons']
        if not 0<=index<len(buttons): return []
        is_preset='preset' in buttons[index]
        if is_preset: return [i for i,b in enumerate(buttons) if 'preset' in b]
        fid=buttons[index].get('sequence_folder')
        return [i for i,b in enumerate(buttons) if 'preset' not in b and b.get('sequence_folder')==fid]


    def move_panel_item(self, collection, index, delta):
        if not self.require_dev(): return
        indices=self.panel_indices(collection,index)
        if index not in indices: return
        position=indices.index(index)+delta
        if not 0<=position<len(indices): return
        target=indices[position]
        d=copy.deepcopy(self.data)
        items=list(d[collection].items()) if collection=='scenes' else d[collection]
        items[index],items[target]=items[target],items[index]
        if collection=='scenes': d[collection]=dict(items)
        try: self.save(d,reset=False)
        except Exception as e: return self.error(e)
        if collection=='scenes' or (collection=='show_buttons' and 'preset' in d[collection][target]): self.scenes_page()
        else: self.show_page()


    def panel_order_controls(self, card, collection, index):
        if not self.dev_mode: return
        indices=self.panel_indices(collection,index)
        if index not in indices: return
        position=indices.index(index)
        row=q.Frame(card,fg_color='transparent'); row.pack(fill='x',padx=8,pady=4)
        for text,delta in [('←',-1),('→',1)]:
            q.Button(row,text=text,width=45,height=28,
                state='normal' if 0<=position+delta<len(indices) else 'disabled',
                command=lambda delta=delta:self.move_panel_item(collection,index,delta)).pack(side='left',expand=True,fill='x',padx=2)


    def require_dev(self):
        if self.dev_mode: return True
        self.error('Aktiver Dev-mode under Innstillinger først.')
        return False


    def btn(self,p,t,fn,**kw):
        if getattr(self,"large_editor_buttons",False):
            kw.setdefault("height",40); kw.setdefault("font",("Arial",15))
        b=q.Button(p,text=t,command=fn,**kw); b.pack(fill='x',padx=8,pady=4); return b


    def page(self,title,scroll=True):
        old=getattr(self,'scroll_page',None)
        transition=getattr(self,'_page_transition',None)
        if q._valid(transition):transition.cancel()
        snapshot=None
        old_rect=None
        if (animations() and title!=getattr(self,'current_page',None)
                and q._valid(old) and old.isVisible()
                and not self.flashes and not self.preset_flash):
            snapshot=old.grab()
            old_rect=C.QRect(old.mapTo(self.body,C.QPoint(0,0)),old.size())
        self._page_serial=getattr(self,'_page_serial',0)+1
        serial=self._page_serial
        if snapshot is not None and not snapshot.isNull():
            def reveal():
                if serial!=self._page_serial or getattr(self,'closing',False) or not animations():return
                if self.flashes or self.preset_flash or self.sequence_takeover is not None:return
                target=getattr(self,'scroll_page',None)
                if not q._valid(target) or not target.isVisible() or target is old:return
                new_rect=C.QRect(target.mapTo(self.body,C.QPoint(0,0)),target.size())
                clipped=old_rect.intersected(new_rect)
                if clipped.isEmpty():return
                local=clipped.translated(-old_rect.topLeft())
                dpr=snapshot.devicePixelRatio()
                cropped=snapshot.copy(C.QRect(round(local.x()*dpr),round(local.y()*dpr),
                                                round(local.width()*dpr),round(local.height()*dpr)))
                cropped.setDevicePixelRatio(dpr)
                if not q._valid(getattr(self,'_page_transition',None)):
                    self._page_transition=PageTransition(self.body)
                self._page_transition.start(cropped,clipped)
            # pack/grid changes are coalesced on the first event-loop turn.
            self.after(30,reveal)
        self.close_fixture_inspector(immediate=True)
        self.stop_effect_test()
        self.current_page=title; self.channel_rows=[]
        self.update_nav_highlight(title)
        self._panel_tiles=[]
        self.play_status=None
        self.large_editor_buttons=title in ("Armaturmodeller","Armaturer","Opprett armaturmodell","Rediger armaturmodell","Legg til armatur","Rediger armatur","Legg til WLED-armatur","Rediger WLED-armatur"); self.release_flashes(include_api=False); self.flash_keys={}; self.api_flash_cards={}; self.monitor=None; self.previews={}; self.control_refresh=[]; self.wled_card_updates=[]; self.preview_cache={}
        for w in self.body.winfo_children():
            if w is getattr(self,"channel_cache",None) or w is getattr(self,"control_cache",None) or w is self.player_card: w.pack_forget()
            else: w.destroy()
        q.Label(self.body,text=PAGE_DISPLAY_NAMES.get(title,title),font=('Arial',26,'bold')).pack(anchor='w',padx=20,pady=(12,6))
        if title in ('Lysstyring','Scener','Sekvenser'): self.show_player()
        if not scroll: return
        p=q.ScrollFrame(self.body); p.pack(fill='both',expand=True,padx=10,pady=10); self.scroll_page=p; return p


    def error(self,e): messagebox.showerror('Feil',str(e),parent=self)


    def entry(self,p,label,value=''):
        q.Label(p,text=label).pack(anchor='w',padx=8); e=q.Entry(p); e.insert(0,str(value)); e.pack(fill='x',padx=8,pady=3); return e


    def fold_section(self,parent,key,title,default=False):
        if not hasattr(self,"seen_sections"): self.seen_sections=set()
        if key not in self.seen_sections:
            self.seen_sections.add(key)
            if default: self.expanded_sections.add(key)
        shell=q.Frame(parent,fg_color=theme.PANEL_ALT); shell.pack(fill='x',padx=12,pady=4)
        body=q.Frame(shell,fg_color='transparent')
        def refresh():
            opened=key in self.expanded_sections
            button.configure(text=('▼  ' if opened else '▶  ')+title)
            if opened: body.pack(fill='x',padx=4,pady=(0,6))
            else: body.pack_forget()
        def toggle():
            # Only animate a visual reveal, never the geometry or light values.
            old=getattr(body,'_fold_animation',None)
            if q._valid(old):old.stop();old.deleteLater()
            body._fold_animation=None
            if body.graphicsEffect() is not None:body.setGraphicsEffect(None)
            if key in self.expanded_sections: self.expanded_sections.remove(key)
            else: self.expanded_sections.add(key)
            refresh()
            # Qt graphics proxies (free-position cards) keep their normal
            # rendering path instead of nesting opacity effects.
            free=self.current_page=='Lysstyring' and getattr(self,'free_control_view',None) is not None
            if key in self.expanded_sections and not free and getattr(theme,'UI_ANIMATIONS',True):
                opacity=W.QGraphicsOpacityEffect(body);opacity.setOpacity(.1);body.setGraphicsEffect(opacity)
                anim=q.C.QVariantAnimation(body);body._fold_animation=anim
                anim.setDuration(145);anim.setStartValue(.1);anim.setEndValue(1.)
                anim.valueChanged.connect(lambda v:opacity.setOpacity(float(v)) if q._valid(opacity) else None)
                def done():
                    if q._valid(body) and getattr(body,'_fold_animation',None) is anim:
                        body._fold_animation=None;body.setGraphicsEffect(None)
                    anim.deleteLater()
                anim.finished.connect(done);anim.start()
        button=q.Button(shell,text=title,anchor='w',fg_color=theme.BUTTON,command=toggle)
        button.pack(fill='x',padx=4,pady=4); refresh()
        return body


    def stop_player(self):
        # Stop the visible sequence; a Takeover releases its background unchanged.
        if self.sequence_takeover is not None: self.stop_sequence_takeover()
        else: self.stop_playback(restore=True)
        self.update_player()


    def show_player(self):
        # One shared player with a permanent height, independent of playback state.
        if self.player_card is None:
            card=q.Frame(self.body,fg_color=theme.PANEL,corner_radius=12,border_width=1,border_color=theme.NAV_BUTTON)
            self.player_card=card; self.player_cache={}
            card.setSizePolicy(W.QSizePolicy.Policy.Expanding,W.QSizePolicy.Policy.Fixed)
            # Artwork + content, with preallocated fixed-height rows.
            panel=W.QWidget(card)
            card.layout().addWidget(panel,0,0)
            shell=W.QHBoxLayout(panel)
            shell.setContentsMargins(10,9,12,9);shell.setSpacing(14)
            self.player_artwork=PlayerArtwork(panel)
            shell.addWidget(self.player_artwork)
            content=W.QWidget(panel)
            shell.addWidget(content,1)
            layout=W.QVBoxLayout(content)
            layout.setContentsMargins(0,0,0,0);layout.setSpacing(2)
            header=W.QGridLayout()
            header.setContentsMargins(0,0,0,0)
            header.setHorizontalSpacing(9);header.setVerticalSpacing(1)
            header.setColumnStretch(0,1)
            self.player_mode=_PlayerText(content,11,theme.MUTED,bold=True)
            self.player_title=_PlayerText(content,23,theme.TEXT,bold=True)
            header.addWidget(self.player_mode,0,0)
            header.addWidget(self.player_title,1,0)
            self.player_stop_btn=W.QPushButton('Stopp sekvens',content)
            self.player_stop_btn.setIcon(stop_icon());self.player_stop_btn.setIconSize(QSize(15,15))
            self.player_stop_btn.setFixedSize(138,34)
            self.player_stop_btn.setStyleSheet(theme.css('QPushButton {background:$DANGER; color:$ON_COLOR; border:1px solid $DANGER_BORDER; border-radius:7px; font-weight:bold;} QPushButton:hover {background:$DANGER_HOVER;}'))
            policy=self.player_stop_btn.sizePolicy();policy.setRetainSizeWhenHidden(True)
            self.player_stop_btn.setSizePolicy(policy)
            self.player_stop_btn.clicked.connect(self.stop_player)
            header.addWidget(self.player_stop_btn,0,1,2,1,Qt.AlignmentFlag.AlignVCenter)
            layout.addLayout(header)
            self.player_detail=_PlayerText(content,13,theme.DETAIL_TEXT,lines=2)
            layout.addWidget(self.player_detail)
            # The horizontal bar shows the entire sequence in duration-weighted segments.
            self.player_progress_box=W.QWidget(content)
            progress_layout=W.QHBoxLayout(self.player_progress_box)
            progress_layout.setContentsMargins(0,0,0,0);progress_layout.setSpacing(12)
            self.player_progress=PlayerTimeline(self.player_progress_box)
            self.player_timer=_PlayerText(self.player_progress_box,12,theme.MUTED)
            self.player_progress_box.setFixedHeight(self.player_timer.height())
            policy=self.player_progress_box.sizePolicy();policy.setRetainSizeWhenHidden(True)
            self.player_progress_box.setSizePolicy(policy)
            progress_layout.addWidget(self.player_progress,2)
            progress_layout.addWidget(self.player_timer,3)
            layout.addWidget(self.player_progress_box)
            self.player_next=_PlayerText(content,12,theme.MUTED)
            layout.addWidget(self.player_next)
            # Reserve a single bottom row for underlay and flash notices.
            self.player_notices=W.QWidget(content)
            notices=W.QHBoxLayout(self.player_notices)
            notices.setContentsMargins(0,0,0,0);notices.setSpacing(12)
            self.player_under=_PlayerText(self.player_notices,12,theme.MUTED)
            self.player_flash=_PlayerText(self.player_notices,12,theme.WARNING_SOFT,bold=True)
            notices.addWidget(self.player_under,1);notices.addWidget(self.player_flash,1)
            self.player_notices.setFixedHeight(self.player_under.height())
            layout.addWidget(self.player_notices)
            self.player_layers=ActivityLayers(content)
            layout.addWidget(self.player_layers)
            # Permanently reserve the full layout, including when idle or stopped.
            card.setFixedHeight(shell.sizeHint().height()+2)
            self.player_flip=PlayerFlip(self.player_artwork)
            self.player_artwork.setGraphicsEffect(self.player_flip)
            layout.addStretch(0)
        self.player_flip.reset()
        self.player_cache.pop('face',None)
        for widget in (self.player_mode,self.player_title,self.player_detail,self.player_next,self.player_under,self.player_flash):
            widget.reset_transition()
        self.player_card.pack(fill='x',padx=10,pady=(10,9))
        self.update_player()


    def update_player(self):
        self.refresh_panel_tiles()
        for _,_,button in self.flashes.values():
            if q._valid(button) and hasattr(button,'set_flash_status'):
                button.set_flash_status(True,self.sequence_takeover is not None)
        transition=getattr(self,'_page_transition',None)
        if (self.flashes or self.preset_flash or self.sequence_takeover is not None) and q._valid(transition) and transition.isVisible():
            transition.cancel()
        card=getattr(self,'player_card',None)
        if card is None or not card.winfo_exists() or not card.winfo_manager(): return
        view=self.player_view()
        layers=activity_layers(self)
        self.player_layers.set_layers(layers)
        cache=self.player_cache
        identity=player_identity(view)
        initialized='face' in cache
        changed=initialized and cache['face']!=identity
        flash_changed=cache.get('flash','')!=view['flash']
        # A channel Flash can legally interrupt a sequence or change the
        # underlying manual state. That transition is still not a Flash flip.
        front=self.player_flip.prepare() if changed and not flash_changed else None
        cache['face']=identity
        def update(key,value,fn):
            if key not in cache or cache[key]!=value:
                fn(value); cache[key]=value
        for key,widget in [('mode',self.player_mode),('title',self.player_title),
                           ('timer',self.player_timer),('under',self.player_under),
                           ('flash',self.player_flash)]:
            animate=initialized and key in ('mode','title','under')
            update(key,view[key],lambda value,widget=widget,animate=animate:widget.set_full_text(value,animate=animate))
        detail=view['detail'].replace(' · Modellvarsel:','\nModellvarsel:',1).replace(' · Enhetsvarsel:','\nEnhetsvarsel:',1)
        update('detail',detail,lambda value:self.player_detail.set_full_text(value,animate=initialized))
        update('detail_color',theme.WARNING_TEXT if ('Modellvarsel:' in detail or 'Enhetsvarsel:' in detail) else theme.DETAIL_TEXT,self.player_detail.set_color)
        update('accent',view['accent'],self.player_mode.set_color)
        update('border',view['border'],lambda color:card.configure(border_color=color))
        update('stop',view['stop'],self.player_stop_btn.setText)
        update('stop_visible',bool(view['stop']),self.player_stop_btn.setVisible)
        update('progress_visible',view['progress'] is not None,self.player_progress_box.setVisible)
        update('under_visible',bool(view['under']),self.player_under.setVisible)
        # Actual Flash names are already visible in their own chips. Keep
        # legacy text available in the label/tooltip for status consumers.
        flash_warning=('Enhetsvarsel:' in view['flash'] or 'Modellvarsel:' in view['flash'])
        update('flash_visible',bool(view['flash']) and (flash_warning or not any(x[0]=='flash' for x in layers)),self.player_flash.setVisible)
        durations,index,count,step_progress,next_text=timeline_state(self,view)
        update('next',next_text,lambda value:self.player_next.set_full_text(value,animate=initialized))
        kind=mode_icon(view['mode'],view['progress'],view['flash'])
        artwork_accent=theme.ACCENT if view['accent']==theme.MUTED else view['accent']
        self.player_artwork.set_state(kind,artwork_accent,step_progress,index,count)
        self.player_artwork.set_flash(view['flash'])
        self.player_progress.set_segments(durations,view['accent'])
        if view['progress'] is not None:
            update('progress',round(view['progress']*1000),self.player_progress.setValue)
        self.player_flip.start(front)
