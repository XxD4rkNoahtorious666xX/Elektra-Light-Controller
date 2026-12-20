"""Native Qt ELC+ pages."""
import theme
from storage import *
from artnet import validate_artnet_config
from ipaddress import IPv4Address
from ui import widgets as q
from ui.widgets import messagebox, colorchooser, filedialog


class SettingsPages:
    def project_payload(self):
        return dict(format='elektra-light-project',version=1,
                    data=copy.deepcopy(self.data),
                    snapshot=json.loads(SHOW_SNAPSHOT.read_text(encoding='utf-8')) if SHOW_SNAPSHOT.exists() else None)


    def export_project(self):
        if not self.require_dev(): return
        path=filedialog.asksaveasfilename(parent=self,title='Eksporter prosjekt',defaultextension='.elcproject',initialfile='Elektra.elcproject',filetypes=[('Elektra-prosjekt','*.elcproject'),('JSON','*.json')])
        if not path: return
        try:
            target=Path(path)
            if target.resolve() in (DATA.resolve(),SHOW_SNAPSHOT.resolve()): raise ValueError('Velg en separat prosjektfil.')
            write_project_json(target,self.project_payload())
        except Exception as e: return self.error(e)
        messagebox.showinfo('Prosjekt eksportert',str(target),parent=self)


    def import_project(self):
        if not self.require_dev(): return
        path=filedialog.askopenfilename(parent=self,title='Importer prosjekt',filetypes=[('Elektra-prosjekt','*.elcproject'),('JSON','*.json'),('Alle filer','*.*')])
        if not path: return
        try:
            d,snapshot=read_project(Path(path))
            if not messagebox.askyesno('Importer prosjekt',f"Importer {len(d['fixtures'])+len(d.get('wled_devices',[]))} armaturer og {len(d['show_buttons'])} showknapper?\n\nDette erstatter nåværende prosjekt og nullstiller lysutgangen. En sikkerhetskopi opprettes først.",parent=self): return
            backup=ROOT/('backup_'+time.strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:8]+'.elcproject')
            write_project_json(backup,self.project_payload())
            old_data=DATA.read_bytes() if DATA.exists() else None
            old_snapshot=SHOW_SNAPSHOT.read_bytes() if SHOW_SNAPSHOT.exists() else None
            self.zero(use_model_defaults=False)
            try:
                if snapshot is None: SHOW_SNAPSHOT.unlink(missing_ok=True)
                else: write_project_json(SHOW_SNAPSHOT,snapshot)
                self.save(d)
                self.zero(use_model_defaults=False)
            except Exception:
                for target,old in ((DATA,old_data),(SHOW_SNAPSHOT,old_snapshot)):
                    if old is None: target.unlink(missing_ok=True)
                    else: target.write_bytes(old)
                self.data=load(); self.sync_wled_workers()
                raise
            self.settings()
            messagebox.showinfo('Prosjekt importert','Prosjektet er lastet inn.\nSikkerhetskopi: '+str(backup),parent=self)
        except Exception as e: self.error(e)


    def api_button_fields(self,p,b):
        box=q.Frame(p,fg_color=theme.PANEL); box.pack(fill='x',padx=8,pady=8)
        q.Label(box,text='Ekstern styring',font=('Arial',16,'bold')).pack(anchor='w',padx=8,pady=(8,2))
        enabled=q.BoolVar(value=b.get('api_enabled',False))
        web=q.BoolVar(value=b.get('web_enabled',False))
        q.CheckBox(box,text='Tillat ekstern aktivering via TCP/API',variable=enabled).pack(anchor='w',padx=8,pady=4)
        q.CheckBox(box,text='Vis og tillat i webklient',variable=web).pack(anchor='w',padx=8,pady=4)
        name=self.entry(box,'API-/webnavn (bokstaver, tall, _ og -)',b.get('api_name',''))
        return enabled,name,web


    def set_api_button_fields(self,item,index,enabled,name,web=None):
        supported='preset' not in item or item.get('mode','Trigger') in ('Trigger','Flash')
        allow=bool(enabled.get()) and supported
        allow_web=bool(web.get()) and supported if web is not None else False
        alias=name.get().strip()
        if allow or allow_web:
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',alias):
                raise ValueError('Oppgi et API-/webnavn med 1–64 bokstaver, tall, _ eller -')
            if any(i!=index and (b.get('api_enabled') or b.get('web_enabled')) and str(b.get('api_name','')).casefold()==alias.casefold() for i,b in enumerate(self.data['show_buttons'])):
                raise ValueError('API-/webnavnet brukes allerede av en annen knapp')
        item.update(api_enabled=allow,web_enabled=allow_web,api_name=alias)


    def api_settings(self,p):
        box=q.Frame(p,fg_color=theme.PANEL); box.pack(fill='x',padx=8,pady=12)
        q.Label(box,text='TCP / JSON API',font=('Arial',20,'bold')).pack(anchor='w',padx=8,pady=8)
        status=q.Label(box,text=self.api_status_text(),wraplength=550); status.pack(anchor='w',padx=8)
        enabled=q.BoolVar(value=self.api_config['enabled'])
        q.CheckBox(box,text='Aktiver API-server',variable=enabled).pack(anchor='w',padx=8,pady=6)
        host=self.entry(box,'Lytteadresse (127.0.0.1 lokalt, egen LAN-IP eller 0.0.0.0)',self.api_config['host'])
        port=self.entry(box,'TCP-port',self.api_config['port'])
        token=self.entry(box,'API-nøkkel (deles kun med EKS)',self.api_config['token'])
        def copy_token():
            self.clipboard_clear(); self.clipboard_append(token.get())
        self.btn(box,'Kopier API-nøkkel',copy_token)
        def apply():
            if not self.require_dev(): return
            try:
                config=validate_config(dict(enabled=bool(enabled.get()),host=host.get().strip(),port=int(port.get()),token=token.get().strip()))
                if config['enabled'] and config['host']!='127.0.0.1' and not messagebox.askyesno('Tillat LAN-tilgang','API-et bruker ukryptert TCP. Bruk bare internt, betrodd nettverk og ikke åpne porten mot internett. Fortsette?',parent=self): return
                old=self.api_config
                self.stop_api_server(); self.api_config=config
                try:
                    if config['enabled']: self.start_api_server()
                    write_project_json(API_CONFIG,config)
                except Exception:
                    self.stop_api_server(); self.api_config=old
                    if old['enabled']:
                        try: self.start_api_server()
                        except Exception as e: self.api_error=str(e)
                    raise
                self.api_error=''
                self.settings()
            except Exception as e:
                self.error(e)
                if status.winfo_exists(): status.configure(text=self.api_status_text())
        self.btn(box,'Lagre API-innstillinger',apply,fg_color=theme.SUCCESS)
        q.Label(box,text='Kun API-merkede sekvens- og makroknapper kan brukes eksternt (Trigger og Flash). API-serveren kjører også i brukermodus.',wraplength=550,justify='left').pack(anchor='w',padx=8,pady=8)


    def web_mobile_urls(self,config):
        """Show real IPv4 addresses, never a loopback or a placeholder QR."""
        port=config['port']; host=config['host']
        def usable(ip):
            try:
                address=ipaddress.IPv4Address(ip)
                return not (address.is_loopback or address.is_unspecified or address.is_multicast or address.is_reserved)
            except ValueError: return False
        if host!='0.0.0.0':
            return [f'http://{host}:{port}'] if usable(host) else []
        candidates=set(); preferred=None
        try:
            candidates.update(r[4][0] for r in socket.getaddrinfo(socket.gethostname(),None,socket.AF_INET))
        except OSError: pass
        # Select the interface used by the default route; UDP connect only
        # resolves the local route here, no data is transmitted.
        try:
            with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as probe:
                probe.connect(('192.0.2.1',9))
                preferred=probe.getsockname()[0]
                candidates.add(preferred)
        except OSError: pass
        ips=sorted((ip for ip in candidates if usable(ip)),
                   key=lambda ip:(ip!=preferred,ipaddress.IPv4Address(ip).is_link_local,int(ipaddress.IPv4Address(ip))))
        return [f'http://{ip}:{port}' for ip in ips]


    def web_urls(self,config):
        host=config['host']; port=config['port']
        if host!='0.0.0.0': return [f'http://{host}:{port}']
        return self.web_mobile_urls(config) or [f'http://PC-ENS-IP:{port}']


    @staticmethod
    def web_qr_image(url):
        # Optional dependency: missing QR support must not stop the light controller.
        # By default the URL is credential-free; optional web-code autofill uses a fragment.
        import qrcode
        qr=qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,box_size=7,border=4)
        qr.add_data(url)
        qr.make(fit=True)
        return qr.make_image(fill_color='black',back_color='white').convert('RGB')


    def web_qr_settings(self,parent):
        panel=q.Frame(parent,fg_color=theme.DIALOG); panel.pack(fill='x',padx=8,pady=(8,12))
        q.Label(panel,text='Koble til med QR-kode',font=('Arial',17,'bold')).pack(anchor='w',padx=12,pady=(10,2))
        q.Label(panel,text='Skann med telefonens kamera. Telefonen må være på samme tilgjengelige lokalnett.',wraplength=540,justify='left',text_color=theme.MUTED).pack(anchor='w',padx=12,pady=(0,6))
        address=q.OptionMenu(panel,values=['Ingen nettverksadresse'])
        address.pack(fill='x',padx=12,pady=4)
        include_code=q.BoolVar(value=False)
        supported=bool(getattr(self,'web_qr_prefill_supported',False))
        # The QLabel draws a native QPixmap and owns its image reference.
        picture=q.Label(panel,text='',bg=theme.DIALOG,borderwidth=0,highlightthickness=0)
        picture.qr_image=None
        picture.pack(padx=12,pady=6)
        info=q.Label(panel,text='',wraplength=540,justify='left',text_color=theme.WARNING_TEXT)
        info.pack(anchor='w',padx=12,pady=(0,4))
        available=[]; displayed_url=[None]
        def show_qr(url):
            code_requested=url in available and supported and include_code.get()
            qr_url=url+'/#'+urlencode({'elc_code':self.web_config['code']}) if code_requested else url
            # Include the fill option and current credential in the image cache.
            if url in available and qr_url==displayed_url[0] and picture.qr_image is not None:
                return
            # Clear the old pixmap before replacing it.
            picture.configure(image='')
            picture.qr_image=None
            displayed_url[0]=None
            info.configure(text='')
            if url not in available: return
            try:
                raw=self.web_qr_image(qr_url)
                image=q.pil_to_pixmap(raw)
                picture.configure(image=image)
                picture.qr_image=image
                displayed_url[0]=qr_url
            except ImportError:
                info.configure(text='QR-bibliotek mangler. Installer qrcode[pil] og start ELC+ på nytt.')
            except Exception as e:
                info.configure(text='Kunne ikke generere QR-koden: '+str(e))
        address.configure(command=show_qr)
        warning=q.Label(panel,text='',wraplength=540,justify='left',text_color=theme.WARNING_TEXT)
        def toggle_code():
            if include_code.get() and supported:
                warning.configure(text='QR-koden inneholder webkoden. Vis den bare til personer som skal ha tilgang.')
                if not warning.winfo_manager(): warning.pack(anchor='w',padx=12,pady=(0,4),before=picture)
            else: warning.pack_forget()
            show_qr(address.get())
        code_toggle=q.CheckBox(panel,text='Fyll inn webkoden automatisk',variable=include_code,command=toggle_code)
        code_toggle.pack(anchor='w',padx=12,pady=4,before=picture)
        if not supported:
            code_toggle.configure(state='disabled')
            if self.web_server is not None:
                warning.configure(text='Denne webserverversjonen støtter ikke automatisk utfylling. Bruk vanlig QR-kode.')
                warning.pack(anchor='w',padx=12,pady=(0,4),before=picture)
        def copy_url():
            url=address.get()
            if url in available:
                self.clipboard_clear(); self.clipboard_append(url)
        buttons=q.Frame(panel,fg_color='transparent'); buttons.pack(fill='x',padx=8,pady=(0,6))
        copy_button=q.Button(buttons,text='Kopier webadresse',command=copy_url)
        copy_button.pack(side='left',fill='x',expand=True,padx=4,pady=3)
        def refresh():
            old=address.get()
            available[:]=self.web_mobile_urls(self.web_config) if self.web_server is not None else []
            if not available:
                address.configure(values=['Ingen nettverksadresse'],state='disabled')
                address.set('Ingen nettverksadresse'); copy_button.configure(state='disabled')
                code_toggle.configure(state='disabled')
                include_code.set(False); warning.pack_forget()
                show_qr('')
                if self.web_server is None:
                    message='Aktiver webklienten og lagre webinnstillingene først.'
                elif self.web_config['host'].startswith('127.'):
                    message='Webklienten lytter kun på denne PC-en. Velg 0.0.0.0 eller en lokal IP-adresse og lagre.'
                else:
                    message='Ingen lokal IPv4-adresse funnet. Kontroller nettverkstilkoblingen og oppdater adressene.'
                info.configure(text=message)
                return
            address.configure(values=available,state='normal' if len(available)>1 else 'disabled')
            code_toggle.configure(state='normal' if supported else 'disabled')
            chosen=old if old in available else available[0]
            address.set(chosen); copy_button.configure(state='normal')
            show_qr(chosen)
        q.Button(buttons,text='Oppdater nettverksadresse',command=refresh).pack(side='left',fill='x',expand=True,padx=4,pady=3)
        refresh()


    def web_settings(self,p):
        box=q.Frame(p,fg_color=theme.PANEL); box.pack(fill='x',padx=8,pady=12)
        q.Label(box,text='Webklient (mobil)',font=('Arial',20,'bold')).pack(anchor='w',padx=8,pady=8)
        status=q.Label(box,text=self.web_status_text()+'\n'+'\n'.join(self.web_urls(self.web_config)),wraplength=550,justify='left')
        status.pack(anchor='w',padx=8)
        enabled=q.BoolVar(value=self.web_config['enabled'])
        q.CheckBox(box,text='Aktiver webklient',variable=enabled).pack(anchor='w',padx=8,pady=6)
        host=self.entry(box,'Lytteadresse (0.0.0.0 = lokalt nettverk)',self.web_config['host'])
        port=self.entry(box,'Webport',self.web_config['port'])
        code=self.entry(box,'Webkode (skrives inn på telefonen)',self.web_config['code'])
        def copy_code():
            self.clipboard_clear(); self.clipboard_append(code.get())
        self.btn(box,'Kopier webkode',copy_code)
        def apply():
            if not self.require_dev(): return
            try:
                config=validate_web_config(dict(enabled=bool(enabled.get()),host=host.get().strip(),port=int(port.get()),code=code.get().strip()))
                if config['enabled'] and config['host']!='127.0.0.1' and not messagebox.askyesno('Tillat webstyring','Webklienten bruker ukryptert HTTP. Bruk den kun på et betrodd lokalnett og ikke åpne porten mot internett. Fortsette?',parent=self): return
                old=self.web_config
                self.stop_web_server(); self.web_config=config
                try:
                    if config['enabled']: self.start_web_server()
                    write_project_json(WEB_CONFIG,config)
                except Exception:
                    self.stop_web_server(); self.web_config=old
                    if old['enabled']:
                        try: self.start_web_server()
                        except Exception as e: self.web_error=str(e)
                    raise
                self.web_error=''
                self.settings()
            except Exception as e:
                self.error(e)
                if status.winfo_exists(): status.configure(text=self.web_status_text())
        self.btn(box,'Lagre webinnstillinger',apply,fg_color=theme.SUCCESS)
        self.web_qr_settings(box)
        q.Label(box,text='Telefonen viser bare knapper med «Vis og tillat i webklient». TCP-API-et trenger ikke være aktivt.',wraplength=550,justify='left').pack(anchor='w',padx=8,pady=8)


    def artnet_settings(self,p):
        box=q.Frame(p,fg_color=theme.PANEL); box.pack(fill='x',padx=8,pady=12)
        q.Label(box,text='Art-Net · DMX-utgang',font=('Arial',20,'bold')).pack(anchor='w',padx=8,pady=8)
        current=self.artnet_config
        enabled=q.BoolVar(value=current['enabled'])
        q.CheckBox(box,text='Aktiver Art-Net',variable=enabled).pack(anchor='w',padx=8,pady=6)
        host=self.entry(box,'Mottakerens IPv4-adresse (127.0.0.1 = samme PC)',current['host'])
        base=self.entry(box,'Art-Net startadresse (0 = univers 1 i ELC ved standardoppsett)',current['base'])
        count=self.entry(box,'Antall universer fra ELC (1–8)',current['universes'])
        q.Label(box,text='Sender ferdige DMX-verdier via UDP-port 6454. uDMX fungerer samtidig. Ingen automatisk oppdagelse av enheter.',wraplength=550,justify='left').pack(anchor='w',padx=8,pady=6)
        if self.artnet_error:
            q.Label(box,text=self.artnet_error,text_color=theme.WARNING_TEXT,wraplength=550).pack(anchor='w',padx=8)
        def apply():
            if not self.require_dev(): return
            try:
                config=validate_artnet_config(dict(enabled=bool(enabled.get()),host=host.get().strip(),base=int(base.get()),universes=int(count.get())))
                if config['enabled'] and SIMULATE and not IPv4Address(config['host']).is_loopback:
                    raise ValueError('Simuleringsmodus tillater bare Art-Net til samme PC.')
                if config['enabled'] and not IPv4Address(config['host']).is_loopback:
                    if not messagebox.askyesno('Aktiver nettverksutgang','Art-Net kan styre fysiske lys på mottakeren. Kontroller IP-adresse og univers. Bruk bare et betrodd, lokalt nettverk. Fortsette?',parent=self): return
                # Transport configuration is separate from project/scenes.
                write_project_json(ARTNET_CONFIG,config)
                self.stop_artnet_output()
                self.artnet_config=config; self.artnet_error=''
                if config['enabled']:
                    try: self.start_artnet_output()
                    except Exception as e: self.artnet_error=str(e)
                self.settings()
            except Exception as e: self.error(e)
        self.btn(box,'Lagre Art-Net-innstillinger',apply,fg_color=theme.SUCCESS)

    def settings(self):
        if not self.require_dev(): return
        p=self.page('Innstillinger'); self.btn(p,'Deaktiver Dev-mode' if self.dev_mode else 'Aktiver Dev-mode',self.toggle_dev);  q.Label(p,text='Utgang: uDMX USB – univers 1 (25 Hz)\nArt-Net: valgfri utgang for univers 1–8. Se Tilkoblinger.\nKonfigurasjon: '+str(DATA),wraplength=700).pack(pady=20)
        self.artnet_settings(p)
        self.api_settings(p)
        self.web_settings(p)
        self.btn(p,'Eksporter prosjekt',self.export_project,height=42)
        self.btn(p,'Importer prosjekt',self.import_project,height=42)
        q.Label(p,text='Import erstatter prosjektet. Eksport inkluderer lagrede oppsett, ikke aktive effekter.',wraplength=650).pack(pady=12)


