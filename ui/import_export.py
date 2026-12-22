"""Project and portable 3D fixture model transfer, collected on one page."""
import copy
import json
import re
import time
import uuid
from pathlib import Path

import theme
from storage import DATA, SHOW_SNAPSHOT, API_CONFIG, WEB_CONFIG, ARTNET_CONFIG, ROOT, load, read_project, write_project_json
from core import channel_name
from model_exchange import import_model, export_model, validate_for_channels, channel_mapping
from simulation_library import (LIBRARY, LINKS, prepare_visuals, project_data_for_disk,
    register_simulation, bind_simulation, unbind_simulation, delete_simulation, linked_models, source_channels)
from ui.simulation_thumbnail import SimulationThumbnail
from ui import widgets as q
from ui.widgets import messagebox, filedialog


PAGE_TITLE = 'Import / eksport'
MODEL_FILETYPES = [('Elektra 3D-modell', '*.elcmodel')]


def suggested_model_filename(name):
    """Portable default filename; don't use a model name as a filesystem path."""
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', str(name)).strip(' .')[:100].rstrip(' .')
    return 'ELC_'+(clean or 'Modell')+'.elcmodel'


class ImportExportPages:
    def project_payload(self):
        return dict(format='elektra-light-project',version=1,
                    data=project_data_for_disk(self.data),
                    snapshot=json.loads(SHOW_SNAPSHOT.read_text(encoding='utf-8')) if SHOW_SNAPSHOT.exists() else None)


    def export_project(self):
        if not self.require_dev(): return
        path=filedialog.asksaveasfilename(parent=self,title='Eksporter prosjekt',defaultextension='.elcproject',initialfile='Elektra.elcproject',filetypes=[('Elektra-prosjekt','*.elcproject'),('JSON','*.json')])
        if not path: return
        try:
            target=Path(path)
            self._check_transfer_path(target)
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
            self.import_export_page()
            messagebox.showinfo('Prosjekt importert','Prosjektet er lastet inn.\nSikkerhetskopi: '+str(backup),parent=self)
        except Exception as e: self.error(e)


    @staticmethod
    def _check_transfer_path(target):
        protected = (DATA, SHOW_SNAPSHOT, API_CONFIG, WEB_CONFIG, ARTNET_CONFIG)
        if target.resolve() in {path.resolve() for path in protected}:
            raise ValueError('Velg en separat fil. ELC+s aktive konfigurasjonsfiler må ikke overskrives.')

    def import_simulation(self, selected_model=None):
        if not self.require_dev(): return
        filename = filedialog.askopenfilename(parent=self, title='Importer armatursimulering',
                                             filetypes=MODEL_FILETYPES)
        if not filename: return
        try:
            profile = import_model(filename)
            d = prepare_visuals(copy.deepcopy(self.data))
            identifier, created = register_simulation(d, profile)
            if created:
                self.save(d, reset=False)
            else:
                messagebox.showinfo('Allerede importert', 'Den samme simuleringen finnes allerede i biblioteket.', parent=self)
            self.import_export_page(selected_model)
        except Exception as exc:
            self.error(exc)

    def export_simulation(self, identifier):
        if not self.require_dev(): return
        try:
            profile = self.data[LIBRARY][identifier]
            filename = filedialog.asksaveasfilename(
                parent=self, title='Eksporter armatursimulering', defaultextension='.elcmodel',
                initialfile=suggested_model_filename(profile['name']), filetypes=MODEL_FILETYPES)
            if not filename: return
            target = Path(filename)
            if target.suffix.lower() != '.elcmodel':
                raise ValueError('Bruk filendelsen .elcmodel.')
            self._check_transfer_path(target)
            # Export the untouched library profile, not a fixture-specific remapping.
            export_model(target, profile)
            messagebox.showinfo('Armatursimulering eksportert', str(target), parent=self)
        except Exception as exc:
            self.error(exc)

    def _choose_armatur(self, title, text, names):
        if not names:
            return None
        name, ok = q.W.QInputDialog.getItem(self, title, text, names, 0, False)
        return name if ok else None

    def link_simulation(self, identifier, selected_model=None):
        if not self.require_dev(): return
        try:
            profile = self.data[LIBRARY][identifier]
            models = self.data['models']
            required = max(source_channels(profile), default=0)
            if selected_model is None:
                names = sorted((name for name, channels in models.items()
                                if len(channels) >= required), key=str.casefold)
                if not names:
                    raise ValueError(f'Ingen DMX-profiler har nok DMX-kanaler (trenger {required}). Opprett eller rediger en DMX-profil først.')
                target = self._choose_armatur('Knytt 3D-modell', 'Velg DMX-profil:', names)
                if target is None: return
            else:
                target = selected_model
            channels = models[target]
            validate_for_channels(profile, len(channels))
            old = self.data[LINKS].get(target)
            if old and old['simulation'] == identifier:
                return
            rows = [f'K{ch} · {channel_name(channels[ch-1])} — {label}'
                    for label,ch in channel_mapping(profile)]
            mapping = '\n'.join(rows[:20])
            if len(rows)>20: mapping += f'\n… og {len(rows)-20} koblinger til'
            prompt = f'Knytt «{profile["name"]}» til «{target}»?'
            if old:
                prompt += f'\n\nBytter fra «{self.data[LIBRARY][old["simulation"]]["name"]}». Den gamle simuleringen beholdes i biblioteket.'
            prompt += '\n\nKontroller relative DMX-koblinger:\n' + (mapping or 'Ingen DMX-koblinger; statisk modell.')
            prompt += '\n\nDette endrer bare visualiseringen – ikke DMX-oppsettet eller scener.'
            if not messagebox.askyesno('Knytt 3D-modell', prompt, parent=self): return
            d = prepare_visuals(copy.deepcopy(self.data))
            bind_simulation(d, target, identifier)
            self.save(d, reset=False)
            self.import_export_page(selected_model)
        except Exception as exc:
            self.error(exc)

    def unlink_simulation(self, identifier, selected_model=None):
        if not self.require_dev(): return
        names = linked_models(self.data, identifier)
        if selected_model is not None:
            target = selected_model if selected_model in names else None
        elif len(names)==1:
            target = names[0]
        else:
            target = self._choose_armatur('Koble fra simulering', 'Velg DMX-profil:', names)
        if target is None: return
        if not messagebox.askyesno('Koble fra simulering',
                f'Koble 3D-modellen fra «{target}»? Simuleringen beholdes i biblioteket.', parent=self): return
        try:
            d = prepare_visuals(copy.deepcopy(self.data))
            unbind_simulation(d, target)
            self.save(d, reset=False)
            self.import_export_page(selected_model)
        except Exception as exc:
            self.error(exc)

    def remove_simulation(self, identifier, selected_model=None):
        if not self.require_dev(): return
        try:
            d = prepare_visuals(copy.deepcopy(self.data))
            profile = d[LIBRARY][identifier]
            delete_simulation(d, identifier)  # Refuses deletion while any binding exists.
            if not messagebox.askyesno('Slett simulering',
                    f'Slett «{profile["name"]}» fra biblioteket? Eksporterte .elcmodel-filer berøres ikke.',
                    parent=self): return
            self.save(d, reset=False)
            self.import_export_page(selected_model)
        except Exception as exc:
            self.error(exc)

    def import_export_page(self, selected_model=None):
        if not self.require_dev(): return
        p = self.page(PAGE_TITLE)
        data = self.data
        models = data['models']
        library = data.get(LIBRARY, {})
        links = data.get(LINKS, {})
        selected_model = selected_model if selected_model in models else None
        fixtures = data['fixtures']

        project = q.Frame(p, fg_color=theme.PANEL, corner_radius=10,
                          border_width=1, border_color=theme.BORDER)
        project.pack(fill='x', padx=8, pady=(2,12))
        q.Label(project, text='Hele prosjektet', font=('Arial',20,'bold'), anchor='w').pack(
            fill='x', padx=15, pady=(13,4))
        fixture_count = len(fixtures) + len(data.get('wled_devices', []))
        q.Label(project, text=f'{fixture_count} armaturer  ·  {len(models)} DMX-profiler  ·  {len(library)} 3D-simuleringer',
                text_color=theme.MUTED, anchor='w', wraplength=500).pack(fill='x', padx=15, pady=(0,4))
        q.Label(project, text='Inkluderer lagrede scener, sekvenser, armaturer og 3D-simuleringer – ikke aktive effekter.',
                anchor='w', justify='left', wraplength=530).pack(fill='x', padx=15, pady=(0,8))
        row = q.Frame(project, fg_color='transparent')
        row.pack(fill='x', padx=11, pady=(2,3))
        q.Button(row, text='Importer prosjekt …', command=self.import_project, height=42,
                 fg_color=theme.BUTTON).pack(side='left', fill='x', expand=True, padx=4)
        q.Button(row, text='Eksporter prosjekt …', command=self.export_project, height=42,
                 fg_color=theme.SUCCESS).pack(side='left', fill='x', expand=True, padx=4)
        q.Label(project, text='Import erstatter nåværende prosjekt og oppretter en sikkerhetskopi først.',
                text_color=theme.WARNING_TEXT, anchor='w', justify='left', wraplength=530).pack(
                    fill='x', padx=15, pady=(4,13))

        section = q.Frame(p, fg_color=theme.PANEL, corner_radius=10,
                          border_width=1, border_color=theme.BORDER)
        section.pack(fill='x', padx=8, pady=(2,10))
        q.Label(section, text='3D-simuleringsbibliotek', font=('Arial',20,'bold'), anchor='w').pack(
            fill='x', padx=15, pady=(13,4))
        q.Label(section, text='3D-modeller inneholder geometri og visualisering. De lagres separat fra DMX-profiler, som definerer kanaloppsettet.',
                text_color=theme.MUTED, anchor='w', justify='left', wraplength=510).pack(
                    fill='x', padx=15, pady=(0,9))
        top = q.Frame(section, fg_color='transparent')
        top.pack(fill='x', padx=11, pady=(0,8))
        q.Button(top, text='+ Importer simulering …', height=40, fg_color=theme.SUCCESS,
                 command=lambda:self.import_simulation(selected_model)).pack(side='left',fill='x',expand=True,padx=4)
        if selected_model is not None:
            q.Button(top, text='Vis hele biblioteket', height=40,
                     command=self.import_export_page).pack(side='right',padx=4)
            linked = links.get(selected_model)
            selected_status = library[linked['simulation']]['name'] if linked else 'Ingen 3D-modell'
            q.Label(section, text=f'Valgt DMX-profil: {selected_model}  ·  {len(models[selected_model])} DMX-kanaler\nNå: {selected_status}',
                    text_color=theme.ACCENT, anchor='w', justify='left', wraplength=510).pack(fill='x',padx=15,pady=(0,9))
        elif not models:
            q.Label(section, text='Du kan importere simuleringer nå og knytte dem til DMX-profiler senere.',
                    text_color=theme.MUTED, anchor='w',wraplength=510).pack(fill='x',padx=15,pady=4)
        if not library:
            q.Label(section, text='Ingen simuleringer i biblioteket ennå.', anchor='w', text_color=theme.MUTED).pack(
                fill='x',padx=15,pady=(12,18))
            return
        filter_row = q.Frame(section, fg_color='transparent')
        filter_row.pack(fill='x', padx=11, pady=(0,5))
        search = q.Entry(filter_row, placeholder_text='Søk etter simulering …', height=36)
        search.pack(side='left',fill='x',expand=True,padx=4)
        q.Button(filter_row,text='Vis alle',height=36,width=84,
                 command=lambda:search.delete(0,'end')).pack(side='right',padx=4)
        summary = q.Label(section,text='',text_color=theme.MUTED,anchor='w')
        summary.pack(fill='x',padx=15,pady=(0,5))
        grid = q.Frame(section,fg_color='transparent')
        grid.pack(fill='x',padx=10,pady=(0,11))
        empty = q.Label(section,text='Ingen simuleringer matcher søket.',text_color=theme.MUTED,anchor='w')
        cards = []
        for identifier,profile in sorted(library.items(),key=lambda item:item[1]['name'].casefold()):
            names = linked_models(data,identifier)
            required = max(source_channels(profile), default=0)
            shell = q.Frame(grid,fg_color=theme.CANVAS,corner_radius=8,border_width=1,border_color=theme.BORDER)
            SimulationThumbnail(shell,profile,height=152).pack(fill='x',padx=9,pady=(9,4))
            q.Label(shell,text=profile['name'],font=('Arial',16,'bold'),anchor='w',wraplength=245).pack(
                fill='x',padx=12,pady=(5,3))
            rules=len(profile.get('channel_rules',[]))
            groups=len(profile.get('light_groups',[]))
            q.Label(shell,text=f'{required} DMX-kanaler · {rules} intervaller · {groups} lysgrupper',
                    text_color=theme.MUTED,anchor='w',wraplength=245).pack(fill='x',padx=12,pady=(0,4))
            status = 'Knyttet til: '+', '.join(names) if names else 'Ikke knyttet til en DMX-profil'
            q.Label(shell,text=status,text_color=theme.SUCCESS_TEXT if names else theme.MUTED,
                    wraplength=245,anchor='w',justify='left').pack(fill='x',padx=12,pady=(0,7))
            compatible = any(len(ch)>=required for ch in models.values()) if selected_model is None else len(models[selected_model])>=required
            if selected_model in names:
                q.Button(shell,text='Koble fra valgt DMX-profil',height=35,
                         command=lambda i=identifier:self.unlink_simulation(i,selected_model)).pack(fill='x',padx=10,pady=3)
            else:
                text = ('Knytt til valgt DMX-profil' if selected_model else 'Knytt til DMX-profil …') if compatible else 'Ingen kompatibel DMX-profil'
                q.Button(shell,text=text,height=35,state='normal' if compatible else 'disabled',
                         command=lambda i=identifier:self.link_simulation(i,selected_model)).pack(fill='x',padx=10,pady=3)
            if selected_model is None and names:
                q.Button(shell,text='Koble fra DMX-profil …',height=33,
                         command=lambda i=identifier:self.unlink_simulation(i)).pack(fill='x',padx=10,pady=3)
            actions=q.Frame(shell,fg_color='transparent')
            actions.pack(fill='x',padx=6,pady=(3,9))
            q.Button(actions,text='Eksporter …',height=34,
                     command=lambda i=identifier:self.export_simulation(i)).pack(side='left',fill='x',expand=True,padx=4)
            delete=q.Button(actions,text='Slett',height=34,fg_color=theme.DANGER,
                            state='disabled' if names else 'normal',
                            command=lambda i=identifier:self.remove_simulation(i,selected_model))
            if names:delete.setToolTip('Koble fra alle DMX-profiler før sletting.')
            delete.pack(side='right',fill='x',expand=True,padx=4)
            cards.append((shell,(profile['name']+' '+' '.join(names)).casefold()))
        layout=[None]
        def reflow(*_):
            cols=max(1,min(3,grid.winfo_width()//300))
            terms=search.get().casefold().split()
            visible=[i for i,(_,label) in enumerate(cards) if all(term in label for term in terms)]
            key=(cols,tuple(visible))
            if key==layout[0]:return
            layout[0]=key
            for col in range(3):grid.grid_columnconfigure(col,weight=1 if col<cols else 0)
            for i,(card,_) in enumerate(cards):
                if i not in visible:card.grid_remove()
            for pos,i in enumerate(visible):
                cards[i][0].grid(row=pos//cols,column=pos%cols,sticky='nsew',padx=5,pady=5)
            if visible:empty.pack_forget()
            else:empty.pack(fill='x',padx=15,pady=8)
            summary.configure(text=f'Viser {len(visible)} av {len(cards)} simuleringer')
        grid.bind('<Configure>',reflow,add='+')
        search.textChanged.connect(reflow)
        reflow()
