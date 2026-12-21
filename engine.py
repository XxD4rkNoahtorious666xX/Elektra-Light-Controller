"""ELC runtime: light states, rendering, effect and preset evaluation, sequence
playback and API dispatch. Presentation updates use small callbacks on the
window mixin; all state transitions still run on a single GUI event thread.
USB and WLED transports keep their independent I/O workers.
"""
import theme
from storage import *
from simulation import SimWLEDOutput
from room_aim import room_plan, fixture_calibration, solutions, current_physical, apply_aim_state, number

class EngineMixin:
    def save(self,d,reset=True):
        if not self.dev_mode: raise PermissionError("Dev-mode kreves for å endre konfigurasjon")
        validate(d['models'],d['fixtures']); validate_wled_devices(d); validate_scene_layout(d); validate_sequence_layout(d); tmp=DATA.with_suffix('.tmp'); tmp.write_text(json.dumps(d,ensure_ascii=False,indent=2),encoding='utf-8'); tmp.replace(DATA); self.data=d
        self.sync_wled_workers()
        if reset:
            cache=getattr(self,"channel_cache",None)
            if cache is not None: cache.destroy(); self.channel_cache=None; self.channel_rows=[]
        if reset:
            self.stop_sequence_takeover(); self.release_flashes(); self.stop_playback()
            self.states={k:v for k,v in self.states.items() if isinstance(k,str)}; self.selected.clear()
            self.player_source=('manual','Manuelt lysoppsett','Armaturkonfigurasjon endret')


    def wled_blocked(self,device,info):
        return not device.get('mac') or info.get('identity') in ('mismatch','no_mac','unverified')


    def sync_wled_workers(self):
        devices={wled_key(d):d for d in self.data.get('wled_devices',[])}
        for key,worker in list(self.wled_workers.items()):
            device=devices.get(key)
            expected=device.get('mac') if device else None
            if device is None or worker.host!=device['host'] or worker.expected_mac!=expected:
                worker.stop(); del self.wled_workers[key]
                # An IP change on the same verified physical device preserves the desired
                # logical state. A changed/unconfirmed identity must never inherit it.
                if device is None or not expected or worker.expected_mac!=expected:
                    self.states.pop(key,None)
        for key,device in devices.items():
            if key not in self.wled_workers:
                worker=(SimWLEDOutput if SIMULATE else WLEDOutput)(device['host'],expected_mac=device.get('mac')); self.wled_workers[key]=worker; worker.start()


    def update_wled(self):
        # All worker communication is asynchronous; this method runs on the Qt GUI thread.
        now=time.monotonic()
        refresh=now>=self.wled_status_time
        if refresh: self.wled_status_time=now+.3
        for key,worker in self.wled_workers.items():
            if refresh:
                info=worker.status(); actual=info.get('state')
                if actual is not None and info.get('identity')=='verified':
                    if key not in self.states:
                        self.states[key]=actual
                    elif 'seg' not in self.states[key]:
                        self.states[key]={**actual,**self.states[key]}
                    # A device first discovered during an ordinary sequence
                    # needs its actual starting state in the restore snapshot.
                    playback=self.playback
                    if playback is not None:
                        previous=playback['previous_states'].get(key)
                        if not isinstance(previous,dict) or 'seg' not in previous:
                            playback['previous_states'][key]=copy.deepcopy(self.states[key])
            active=self.sequence_takeover['states'] if self.sequence_takeover is not None else self.states
            state=active.get(key,self.states.get(key))
            if self.sequence_takeover is None:
                state=self.effective_wled_state(key,state)
            worker.publish(state)


    def effective_wled_state(self,key,state):
        # Exactly as DMX Flash: priority wins per parameter, then last press at equal priority.
        # Never write the overlay back to the manual state.
        for flash in sorted(self.preset_flash.values(),key=lambda x:(x['level'],x['serial'])):
            values=flash.get('wled_targets',{}).get(key)
            if not values: continue
            try: state=apply_wled_values(state,values)
            except (ValueError,KeyError,TypeError): continue
        return state


    def wled_change(self,key,change):
        device=next((d for d in self.data.get('wled_devices',[]) if wled_key(d)==key),None)
        if device is None or self.wled_blocked(device,self.wled_workers[key].status()): return
        if key not in self.states or 'seg' not in self.states[key]: return
        self.stop_playback()
        change(self.states[key]); self.mark_player_manual()


    def wled_unavailable(self,device,states=None):
        """Return a per-device skip reason; never bypass MAC verification."""
        states=self.states if states is None else states
        if not device.get('mac'): return 'MAC ikke bekreftet'
        key=wled_key(device)
        worker=getattr(self,'wled_workers',{}).get(key)
        if worker is None: return 'ikke tilkoblet'
        info=worker.status()
        identity=info.get('identity')
        if identity=='mismatch': return 'feil enhet på IP-adressen'
        if identity in ('no_mac','unverified'): return 'MAC ikke verifisert'
        if not info.get('online') or identity!='verified': return 'frakoblet / venter på tilkobling'
        actual=info.get('state')
        if not isinstance(actual,dict) or not isinstance(actual.get('seg'),list):
            return 'venter på lystilstand'
        state=states.get(key)
        if not isinstance(state,dict) or not isinstance(state.get('seg'),list):
            return 'venter på lystilstand'
        return None


    @staticmethod
    def device_note(notes,name,reason):
        if notes is not None: notes.append(f'Enhet {name}: {reason}')


    def add_wled_scene_states(self,scene,states,base=None,notes=None):
        # Keep omitted and unavailable WLED devices unchanged, including their
        # previous desired state. Never install a temporary scene without a
        # known underlying state that can be restored.
        baseline=self.states if base is None else base
        if base is not None:
            states.update({k:copy.deepcopy(v) for k,v in base.items() if isinstance(k,str)})
        devices={d['id']:d for d in self.data.get('wled_devices',[])}
        for fid,entry in scene.items():
            if isinstance(entry,dict) and entry.get('type')=='wled' and fid not in devices:
                self.device_note(notes,entry.get('name',fid),'WLED-armaturet mangler')
        for fid,device in devices.items():
            entry=scene.get(fid)
            if entry is None: continue
            reason=self.wled_unavailable(device,baseline)
            if reason:
                self.device_note(notes,device['name'],reason); continue
            try:
                if entry.get('type')!='wled': raise ValueError('inkompatibelt WLED-armatur')
                value=normalize_state(entry['state'])
                # Never send a saved segment to a segment ID that no longer exists.
                ids={row['id'] for row in self.wled_workers[wled_key(device)].status()['state']['seg']}
                if not {row['id'] for row in value['seg']} <= ids:
                    raise ValueError('lagret WLED-segment finnes ikke lenger')
            except (ValueError,KeyError,TypeError,AttributeError) as e:
                self.device_note(notes,device['name'],str(e)); continue
            states[wled_key(device)]=value
        return states


    def fixture_state(self,i):
        return self.states.setdefault(i,dict(values={},pattern='Statisk',pan=128,tilt=128,width=40,height=30,speed=.2,phase=0,active=False,random=(0,0),target=(0,0),elapsed=0))


    def capture_scene(self,notes=None,previous=None):
        scene={f['id']: {'model': copy.deepcopy(self.data['models'][f['model']]),
                          'name': f['name'], 'state': copy.deepcopy(self.fixture_state(i))}
                for i,f in enumerate(self.data['fixtures'])}
        for device in self.data.get('wled_devices',[]):
            state=self.states.get(wled_key(device))
            if not isinstance(state,dict) or not isinstance(state.get('seg'),list):
                # On overwrite, retain known saved values rather than silently
                # deleting a disconnected device's part of the scene.
                old=(previous or {}).get(device['id'])
                if isinstance(old,dict) and old.get('type')=='wled':
                    scene[device['id']]=copy.deepcopy(old)
                    self.device_note(notes,device['name'],'tidligere lagret oppsett beholdt')
                else:
                    self.device_note(notes,device['name'],'lystilstand ikke hentet – ikke lagret')
                continue
            reason=self.wled_unavailable(device)
            if reason: self.device_note(notes,device['name'],'sist kjente oppsett lagres')
            scene[device['id']]=dict(type='wled',name=device['name'],state=copy.deepcopy(state))
        if not scene: raise ValueError('Ingen kjent lystilstand å lagre')
        return scene


    @staticmethod
    def scene_zero_state(model):
        # Empty fixture means all DMX slots are zero, even motion/fine and raw.
        return dict(values={j:0 for j in range(len(model))},pattern='Statisk',
                    pan=0,tilt=0,width=40,height=30,speed=.2,phase=0,
                    active=False,random=(0,0),target=(0,0),elapsed=0)


    def scene_fixture_state(self,entry,fixture,model,notes=None):
        if entry is None: return self.scene_zero_state(model)
        prepared,note=scene_entry_for_playback(entry,model,fixture['model'])
        if note and notes is not None: notes.append(f"{fixture['name']}: {note}")
        if prepared is None: return self.scene_zero_state(model)
        st=prepared['state']
        # Normalize persisted numeric keys. Fill missing historical state
        # properties without changing an intentional zero or inactive value.
        base=self.scene_zero_state(model)
        base.update(pan=128,tilt=128,values={})
        base.update(st)
        try:
            base['values']={int(k):v for k,v in base['values'].items() if 0<=int(k)<len(model)}
            if 'raw' in base: base['raw']={str(int(k)):v for k,v in base['raw'].items() if 0<=int(k)<len(model)}
            if 'partial' in base: base['partial']=[str(int(k)) for k in base['partial'] if 0<=int(k)<len(model)]
        except (ValueError,TypeError,AttributeError):
            if notes is not None: notes.append(f"{fixture['name']}: ugyldige kanalverdier – DMX nullstilt")
            return self.scene_zero_state(model)
        # Preserve the visible output of legacy scenes with light gating.
        if base.pop('on',True) is False:
            for j,c in enumerate(model):
                if c['role'] in ['Dimmer','Shutter','Rød','Grønn','Blå','Hvit']: base['values'][j]=c['off']
        return base


    def scene_states(self,name,base=None,notes=None):
        """One scene-loading policy for direct activation and both sequence types."""
        scene=self.data['scenes'].get(name)
        if not isinstance(scene,dict):
            raise ValueError('Scenen finnes ikke lenger. Velg en gyldig scene.')
        if not (self.data['fixtures'] or self.data.get('wled_devices')):
            raise ValueError('Ingen armaturer')
        states={}
        for i,f in enumerate(self.data['fixtures']):
            model=self.data['models'][f['model']]
            states[i]=self.scene_fixture_state(scene.get(f['id']),f,model,notes)
        # Omitted or unavailable WLED devices keep their previous state.
        self.add_wled_scene_states(scene,states,base,notes)
        return states


    @staticmethod
    def scene_note_text(notes):
        if not notes: return ''
        # Connectivity is already visible on each fixture card and the
        # Connections page. Keep these raw notes for API diagnostics, but do
        # not repeat them every time a scene, macro or sequence plays.
        connection_reasons={
            'MAC ikke bekreftet', 'ikke tilkoblet', 'feil enhet på IP-adressen',
            'MAC ikke verifisert', 'frakoblet / venter på tilkobling',
            'venter på lystilstand',
        }
        notes=[n for n in notes if not (
            n.startswith('Enhet ') and n.rpartition(': ')[2] in connection_reasons)]
        # Still flag missing fixtures, changed models/segments and data that
        # could not be saved, because the connection status cannot explain them.
        groups=(('Modellvarsel:',[n for n in notes if not n.startswith('Enhet ')]),
                ('Enhetsvarsel:',[n[6:] for n in notes if n.startswith('Enhet ')]))
        return ' · '.join(prefix+' '+'; '.join(items[:3])+
            (f' (+{len(items)-3})' if len(items)>3 else '') for prefix,items in groups if items)


    def activate_scene(self,name,show=True):
        if show and not self.dev_mode and scene_is_hidden(self.data,name): return False
        notes=[]
        try: new=self.scene_states(name,self.states,notes=notes)
        except Exception as e:
            if show: self.error(e)
            return False
        if not new and not notes:
            if show: self.error('Ingen kompatible armaturer i scenen')
            return False
        if show: self.stop_playback()
        self.states=new; self.frames={u:bytearray(512) for u in range(1,9)}
        detail=self.scene_note_text(notes)
        self.player_source=('scene',name,detail)
        if show: self.playback_message('Sist aktivert: '+name+(' · '+detail if detail else ''))
        return True


    def mark_player_manual(self):
        """A manual edit changes the base, not a running Takeover overlay."""
        kind,name,_=getattr(self,'player_source',('manual','Manuelt lysoppsett',''))
        if kind!='manual':
            prefix={'scene':'Scene','preset':'Makro','snapshot':'Oppsett','blackout':'Blackout'}.get(kind,'')
            self.player_source=('manual','Manuelt lysoppsett',('Endret etter '+prefix.lower()+': '+name) if prefix else 'Manuelt endret')
        elif not getattr(self,'player_source',None) or self.player_source[2]=='Ingen scene eller sekvens valgt':
            self.player_source=('manual','Manuelt lysoppsett','Manuelt endret')


    @staticmethod
    def player_time(seconds,precise=False):
        if precise: return f'{max(0.,seconds):.1f} s'
        n=max(0,int(seconds))
        hours,rest=divmod(n,3600); minutes,sec=divmod(rest,60)
        return f'{hours}:{minutes:02}:{sec:02}' if hours else f'{minutes:02}:{sec:02}'


    def player_view(self,now=None):
        """Create presentation state without touching DMX/WLED or Tk widgets."""
        if now is None: now=time.monotonic()
        base=getattr(self,'player_source',('manual','Manuelt lysoppsett','Ingen scene eller sekvens valgt'))
        takeover=self.sequence_takeover
        p=takeover if takeover is not None else self.playback
        flash_names=[]; flash_notes=[]; flash_output=bool(self.flashes)
        for flash in sorted(self.preset_flash.values(),key=lambda f:(f.get('level',0),f.get('serial',0)),reverse=True):
            name=flash.get('display_name') or flash.get('api_name') or flash.get('preset_name') or 'Makro'
            label=f"{name} (F{flash.get('level',0)})"
            if label not in flash_names: flash_names.append(label)
            flash_output=flash_output or bool(flash.get('targets') or flash.get('wled_targets'))
            for note in flash.get('notes',[]):
                if note not in flash_notes: flash_notes.append(note)
        if self.flashes: flash_names.append(f'{len(self.flashes)} kanal-Flash')
        flash_line=''
        if flash_names:
            shown=', '.join(flash_names[:3])
            if len(flash_names)>3: shown+=f' +{len(flash_names)-3}'
            prefix='Flash holdt · blokkert av Takeover: ' if takeover is not None else (
                'Flash aktiv: ' if flash_output else 'Flash holdt · ingen tilgjengelige mål: ')
            flash_line=prefix+shown
            flash_detail=self.scene_note_text(flash_notes)
            if flash_detail: flash_line+=' · '+flash_detail
        if p is not None:
            if takeover is not None:
                steps=p.get('steps',[])
                durations=[float(x[1]) for x in steps]
                title=p.get('name','Takeover-sekvens')
                loop=p.get('loop',False)
            else:
                b=p['button']; steps=b.get('steps',[])
                durations=[float(x['seconds']) for x in steps]
                title=b.get('name','Sekvens'); loop=b.get('loop',False)
            count=len(steps); index=max(0,min(count,p.get('index',0)))
            total=sum(durations)
            if index:
                step=steps[index-1]
                if takeover is not None:
                    step_kind='Makro' if 'preset' in step[2] else 'Scene'
                    step_label=step[0]
                else:
                    step_kind='Makro' if 'preset' in step else 'Scene'
                    step_label=p.get('step_label') or (self.data['presets'].get(step.get('preset'),{}).get('name','Ukjent makro') if step_kind=='Makro' else step.get('scene','Ukjent scene'))
                seconds=durations[index-1]
                remaining=max(0.,min(seconds,p['deadline']-now))
                elapsed=sum(durations[:index-1])+seconds-remaining
                detail=f'Trinn {index}/{count}  ·  {step_kind}: {step_label}'
                note=p.get('notes_by_step',{}).get(index-1,'') if takeover is not None else (base[2] if base[0] in ('scene','preset') else '')
                if note: detail+=' · '+note
                timer=f'{self.player_time(elapsed,total<10)} / {self.player_time(total,total<10)}    ·    {self.player_time(remaining,True) if seconds<10 else self.player_time(math.ceil(remaining))} igjen av trinn'
            else:
                elapsed=0.; detail='Klargjør første trinn …'; timer=f'{self.player_time(0,total<10)} / {self.player_time(total,total<10)}'
            source='Web' if p.get('api_web') else 'API' if p.get('api_run_id') else 'Lokalt'
            mode=('TAKEOVER-SEKVENS' if takeover is not None else 'SPILLER SEKVENS')+(' · LOOP' if loop else '')+' · '+source
            under=''
            if takeover is not None:
                if self.playback is not None: under='I bakgrunnen: '+self.playback['button'].get('name','Sekvens')
                else: under='Underliggende oppsett: '+base[1]
            return dict(mode=mode,title=title,detail=detail,timer=timer,progress=max(0.,min(1.,elapsed/total)) if total>0 else 0.,
                        accent=theme.DANGER_SOFT if takeover is not None else theme.WARNING_TEXT if ('Modellvarsel:' in detail or 'Enhetsvarsel:' in detail) else theme.SUCCESS_TEXT,
                        border=theme.DANGER_BORDER if takeover is not None else theme.WARNING if ('Modellvarsel:' in detail or 'Enhetsvarsel:' in detail) else theme.ACTIVE_BORDER,
                        stop='Stopp takeover' if takeover is not None else 'Stopp sekvens',
                        under=under,flash=flash_line)
        kind,title,detail=base
        mode={'scene':'AKTIV SCENE','preset':'SIST AKTIVERTE MAKRO','snapshot':'GJENOPPRETTET OPPSETT','blackout':'BLACKOUT','manual':'MANUELL STYRING'}.get(kind,'LYSSTYRING')
        return dict(mode=mode,title=title,detail=detail,timer='',progress=None,
                    accent=theme.DANGER_SOFT if kind=='blackout' else theme.WARNING_TEXT if ('Modellvarsel:' in detail or 'Enhetsvarsel:' in detail) else theme.SUCCESS_TEXT if kind in ('scene','preset','snapshot') else theme.MUTED,
                    border=theme.BLACKOUT_BORDER if kind=='blackout' else theme.WARNING if ('Modellvarsel:' in detail or 'Enhetsvarsel:' in detail) else theme.NAV_BUTTON,stop='',under='',flash=flash_line)


    def playback_message(self,text):
        self.playback_text=text
        self.update_player()


    def stop_playback(self,restore=False,message=None):
        p=self.playback
        if p is None: return
        self.playback=None
        if restore:
            self.states=copy.deepcopy(p['previous_states'])
            self.player_source=copy.deepcopy(p.get('previous_player_source',('manual','Manuelt lysoppsett','Tidligere oppsett gjenopprettet')))
            self.playback_message(message or 'Stoppet – tidligere oppsett gjenopprettet')
        else:
            self.playback_message(message or 'Stoppet – siste scene beholdes')


    def stop_show_sequences(self):
        self.stop_playback(restore=True); self.stop_sequence_takeover()


    def stop_sequence_takeover(self):
        was_active=self.sequence_takeover is not None
        self.sequence_takeover=None
        self.takeover_border.configure(fg_color='transparent')
        self.takeover_status.pack_forget()
        self.takeover_stop.pack_forget()
        if was_active: self.update_player()


    def prepare_sequence_steps(self,b,takeover=False,notes_by_step=None):
        """Both sequence types validate the same scene-loading policy."""
        if not b.get('steps') or not (self.data['fixtures'] or self.data.get('wled_devices')):
            raise ValueError('Ingen trinn eller armaturer')
        prepared=[]
        for number,step in enumerate(b['steps'],1):
            label='Ukjent trinn'
            try:
                if not isinstance(step,dict): raise ValueError('Ugyldig sekvenstrinn')
                try: seconds=float(step.get('seconds'))
                except (TypeError,ValueError): raise ValueError('Ugyldig trinnvarighet') from None
                if not math.isfinite(seconds) or not .1<=seconds<=86400:
                    raise ValueError('Varigheten må være 0,1–86400 sekunder')
                if 'preset' in step:
                    label='Makro'
                    item=self.data['presets'].get(step['preset'])
                    if not isinstance(item,dict):
                        raise ValueError('Makroen finnes ikke lenger. Rediger sekvensen og velg en gyldig makro.')
                    label='Makro: '+item.get('name','Ukjent')
                    self.resolve_preset_targets(item)
                    prepared.append((item['name'],seconds,{'preset':copy.deepcopy(item)}))
                    continue
                name=step.get('scene')
                label='Scene: '+str(name or 'Ikke valgt')
                scene=self.data['scenes'].get(name)
                if not isinstance(scene,dict):
                    raise ValueError('Scenen finnes ikke lenger. Rediger sekvensen og velg en gyldig scene.')
                notes=[]
                states=self.scene_states(name,notes=notes)
                if notes_by_step is not None: notes_by_step[number-1]=self.scene_note_text(notes)
                prepared.append((name,seconds,states))
            except (KeyError,TypeError,ValueError) as e:
                detail=str(e) if not isinstance(e,KeyError) else 'Lagrede scenedata eller makrodata mangler nødvendige felter. Oppdater trinnet i Dev-mode.'
                raise ValueError(f'Trinn {number} ({label}): {detail}') from e
        return prepared


    def start_sequence_takeover(self,b,raise_errors=False):
        self.stop_effect_test()
        # Freeze scene definitions, not the underlying manual state.
        try:
            notes_by_step={}
            steps=self.prepare_sequence_steps(b,takeover=True,notes_by_step=notes_by_step)
        except Exception as e:
            if raise_errors: raise ValueError('Takeover kan ikke startes: '+str(e)) from e
            return self.error('Takeover kan ikke startes: '+str(e))
        self.sequence_takeover=dict(name=b['name'],steps=steps,loop=b.get('loop',False),index=0,deadline=0,states=copy.deepcopy(self.states),notes_by_step=notes_by_step)
        self.advance_sequence_takeover()
        return self.sequence_takeover is not None


    def advance_sequence_takeover(self):
        p=self.sequence_takeover
        if p is None or time.monotonic()<p['deadline']: return
        i=p['index']
        if i>=len(p['steps']):
            if not p['loop']: self.stop_sequence_takeover(); return
            i=0
        name,seconds,states=p['steps'][i]
        if 'preset' in states:
            notes=[]
            try: self.apply_preset_states(states['preset'],p['states'],notes=notes)
            except Exception as e:
                self.stop_sequence_takeover(); self.playback_message('Takeover stoppet: '+str(e)); return
            p['notes_by_step'][i]=self.scene_note_text(notes)
        else:
            previous_wled={k:v for k,v in p['states'].items() if isinstance(k,str)}
            step_states=copy.deepcopy(states)
            notes=[]
            for device in self.data.get('wled_devices',[]):
                key=wled_key(device)
                if key in step_states:
                    reason=self.wled_unavailable(device,p['states'])
                    if reason:
                        step_states.pop(key)
                        self.device_note(notes,device['name'],reason)
            p['states']={**previous_wled,**step_states}
            if notes:
                note=p['notes_by_step'].get(i,'')
                warning=self.scene_note_text(notes)
                if warning not in note: p['notes_by_step'][i]=' · '.join(x for x in (note,warning) if x)
        p['index']=i+1; p['deadline']=time.monotonic()+seconds
        self.takeover_border.configure(fg_color=theme.TAKEOVER)
        if not self.takeover_status.winfo_manager():
            self.takeover_status.pack(fill='x',padx=8,pady=6,before=self.nav_items._parent_frame)
            self.takeover_stop.pack(side='bottom',fill='x',padx=8,pady=4,before=self.nav_items._parent_frame)
        note=p.get('notes_by_step',{}).get(i,'')
        self.takeover_status.configure(text=f"TAKEOVER-SEKVENS AKTIV\n{p['name']}\n{i+1}/{len(p['steps'])}: {name}",fg_color=theme.DANGER)
        self.playback_message(f"{p['name']} · {i+1}/{len(p['steps'])}: {name}"+(' · '+note if note else ''))


    def start_playback(self,b,raise_errors=False):
        if b.get('sequence_takeover', b.get('scene_takeover', False)): return self.start_sequence_takeover(b,raise_errors)
        try:
            self.prepare_sequence_steps(b,takeover=False)
        except Exception as e:
            if raise_errors: raise
            return self.error(e)
        self.stop_playback(restore=True); self.playback=dict(button=copy.deepcopy(b),index=0,deadline=0,previous_states=copy.deepcopy(self.states),previous_player_source=copy.deepcopy(getattr(self,'player_source',('manual','Manuelt lysoppsett','')))); self.advance_playback()
        return self.playback is not None


    def advance_playback(self):
        p=self.playback
        if p is None or time.monotonic()<p['deadline']: return
        b=p['button']; steps=b.get('steps',[]); i=p['index']
        if not steps:
            self.stop_playback(restore=True); return
        if i>=len(steps):
            if not b.get('loop',False):
                self.stop_playback(restore=True,message='Ferdig – tidligere oppsett gjenopprettet'); return
            i=0
        step=steps[i]
        if 'preset' in step:
            label=self.data['presets'].get(step['preset'],{}).get('name','Mangler makro')
            ok=self.activate_preset(step['preset'],show=False)
        else:
            label=step['scene']; ok=self.activate_scene(label,show=False)
        if not ok:
            self.stop_playback(restore=True,message='Stoppet: inkompatibelt eller manglende trinn '+label+' – tidligere oppsett gjenopprettet'); return
        p['index']=i+1; p['deadline']=time.monotonic()+step['seconds']; p['step_label']=label; detail=self.player_source[2]; self.playback_message(f"{b['name']} · {i+1}/{len(steps)} · {label}"+(' · '+detail if detail else ''))


    def effect_options(self,model,kind,current=None):
        opts={'Ingen custom-effekt':None}
        for ident,e in self.data.get('effects',{}).items():
            if effect_compatible(e,model,kind): opts[e['name']+' · '+ident[:6]]=e
        if effect_compatible(current,model,kind) and current not in opts.values(): opts['Lagret: '+current['name']]=current
        return opts


    def effect_channel_allowed(self,c,kind):
        return effect_channel_allowed(c,kind)


    def stop_effect_test(self):
        test=getattr(self,'effect_test',None)
        self.effect_test=None
        if test and test['status'].winfo_exists():
            test['status'].configure(text='Test av',text_color=theme.MUTED)


    def apply_effect_test(self,dt):
        test=getattr(self,'effect_test',None)
        if not test: return
        if not self.dev_mode or self.sequence_takeover is not None:
            self.stop_effect_test(); return
        try:
            effect=test['read'](); i=test['index']; f=self.data['fixtures'][i]
            model=self.data['models'][f['model']]
            if not effect_compatible(effect,model,effect['kind']): raise ValueError('Inkompatibel modell')
            test['time']+=dt
            values=effect_values(effect,model,f,self.fixture_state(i),test['time'],effect['kind'])
        except (ValueError,TypeError,IndexError,KeyError):
            test['status'].configure(text='Test pauset – kontroller verdiene',text_color=theme.WARNING_TEXT); return
        test['status'].configure(text='LIVE-TEST AKTIV',text_color=theme.WARNING_TEXT)
        for j,v in values.items():
            self.frames[f['universe']][f['address']-1+j]=max(0,min(255,int(v)))


    def select_effect(self,i,key,e):
        self.stop_playback(); st=self.fixture_state(i); st[key]=copy.deepcopy(e); st[key+'_time']=0; self.mark_player_manual()


    def flash_key_press(self,event):
        if self.current_page=='Scener' and event.keysym in self.flash_keys:
            self.start_preset_flash('key:'+event.keysym,*self.flash_keys[event.keysym])
            return 'break'


    def flash_key_release(self,event):
        self.release_preset_flash('key:'+event.keysym)


    def resolve_preset_targets(self,item,states=None,notes=None):
        """Resolve valid targets independently. Missing devices are not fatal."""
        states=self.states if states is None else states
        fixtures={f['id']:(i,f) for i,f in enumerate(self.data['fixtures'])}
        devices={d['id']:d for d in self.data.get('wled_devices',[])}
        dmx_targets={}; wled_targets={}
        for fid,target in item['targets'].items():
            if target.get('type')=='wled':
                device=devices.get(fid)
                if device is None:
                    self.device_note(notes,target.get('name',fid),'WLED-armaturet mangler')
                    continue
                reason=self.wled_unavailable(device,states)
                if reason:
                    self.device_note(notes,device['name'],reason)
                    continue
                key=wled_key(device); values=target['values']
                try:
                    actual=self.wled_workers[key].status().get('state')
                    apply_wled_values(actual,values)
                    apply_wled_values(states.get(key),values)
                except (ValueError,KeyError,TypeError) as e:
                    self.device_note(notes,device['name'],str(e)); continue
                wled_targets[key]=values
            else:
                if fid not in fixtures:
                    self.device_note(notes,target.get('name',fid),'DMX-armaturet mangler')
                    continue
                i,f=fixtures[fid]
                if not preset_model_compatible(target,self.data['models'][f['model']]):
                    if notes is not None:
                        notes.append(f"{f['name']}: modellen er endret – oppdater makroen i Dev-mode")
                    continue
                dmx_targets[i]=target
        return dmx_targets,wled_targets


    def start_preset_flash(self,source,ident,button,color,level,raise_errors=False,display_name=None):
        if source in self.preset_flash: return True
        try:
            item=self.data['presets'].get(ident)
            if not item: raise ValueError('Makro finnes ikke')
            notes=[]
            targets,wled_targets=self.resolve_preset_targets(item,notes=notes)
        except Exception as e:
            if raise_errors: raise
            return self.error(e)
        self.flash_serial+=1
        self.preset_flash[source]=dict(preset_name=item['name'],display_name=display_name,targets=copy.deepcopy(targets),wled_targets=copy.deepcopy(wled_targets),notes=notes,button=button,color=color,level=level,serial=self.flash_serial,motion={})
        if button is not None and button.winfo_exists(): button.configure(fg_color=theme.SUCCESS)
        return True


    def release_preset_flash(self,source=None):
        for key in list(self.preset_flash) if source is None else [source]:
            flash=self.preset_flash.pop(key,None)
            if flash is None: continue
            button=flash['button']
            if button is not None and button.winfo_exists() and not any(x['button'] is button for x in self.preset_flash.values()):
                button.configure(fg_color=flash['color'])


    def apply_takeover(self,dt):
        # Overlay only the selected DMX channels; base state is never overwritten.
        for flash in sorted(self.preset_flash.values(),key=lambda x:(x['level'],x['serial'])):
            for i,target in flash['targets'].items():
                f=self.data['fixtures'][i]; model=self.data['models'][f['model']]
                values={int(k):v for k,v in target['channel'].items()}
                params=dict(target['param'])
                if 'pattern' in params and 'movement_effect' not in params: params['movement_effect']=None
                if params:
                    base=self.fixture_state(i)
                    motion=flash['motion'].setdefault(i,{k:copy.deepcopy(base[k]) for k in ('phase','elapsed','random','target')})
                    st={**base,**motion,**params}
                    pos=self.motion_position(st,f,dt)
                    motion.update({k:st[k] for k in ('phase','elapsed','random','target')})
                    for j,c in enumerate(model):
                        role=c['role']
                        for axis,keys in [('Pan',{'pan','width','pattern','speed'}),('Tilt',{'tilt','height','pattern','speed'})]:
                            if role in (axis,axis+' Fine') and keys & params.keys():
                                q=round(pos[axis=='Tilt']/255*65535)
                                values[j]=q%256 if role.endswith('Fine') else q//256
                for kind,key in EFFECT_KEYS.items():
                    if key not in params: continue
                    base=self.fixture_state(i); old=effect_values(base.get(key),model,f,base,base.get(key+'_time',0),kind)
                    clock=flash['motion'].setdefault(i,{})
                    clock[key+'_time']=clock.get(key+'_time',0)+dt
                    new=effect_values(params[key],model,f,{**base,**params},clock[key+'_time'],kind)
                    for j in old.keys()-new.keys():
                        c=model[j]; role=c['role']; v=base['values'].get(j,c['off']) if base['active'] or str(j) in base.get('partial',[]) else 0
                        if role in ('Pan','Pan Fine','Tilt','Tilt Fine') and (base['active'] or role in base.get('partial_motion',[])):
                            q=round(base.get('base_position',(0,0))[role.startswith('Tilt')]/255*65535); v=q%256 if role.endswith('Fine') else q//256
                        values.setdefault(j,v)
                    values.update(new)
                for j,v in values.items():
                    self.frames[f['universe']][f['address']-1+j]=max(0,min(255,int(v)))


    def activate_preset(self,ident,show=True,raise_errors=False):
        item=self.data['presets'].get(ident)
        if not item:
            if raise_errors: raise ValueError('Makro finnes ikke')
            if show: self.error('Makro finnes ikke')
            return False
        notes=[]
        try:
            self.resolve_preset_targets(item)
            if show: self.stop_playback()
            applied=self.apply_preset_states(item,self.states,notes=notes)
        except Exception as e:
            if raise_errors: raise
            if show: self.error(e)
            return False
        detail=self.scene_note_text(notes)
        caption='Valgte makrokanaler aktivert' if applied else 'Ingen tilgjengelige mål'
        self.player_source=('preset',item['name'],caption+(' · '+detail if detail else ''))
        if show:
            self.playback_message('Makro aktivert: '+item['name']+(' · '+detail if detail else ''))
        return True


    def apply_preset_states(self,item,states,notes=None):
        dmx_targets,wled_targets=self.resolve_preset_targets(item,states,notes)
        wled_updates={key:apply_wled_values(states[key],values) for key,values in wled_targets.items()}
        for i,target in dmx_targets.items():
            st=states.setdefault(i,dict(values={},pattern='Statisk',pan=128,tilt=128,width=40,height=30,speed=.2,phase=0,active=False,random=(0,0),target=(0,0),elapsed=0))
            st['values'].update({int(k):v for k,v in target['channel'].items()})
            if 'pattern' in target['param'] and 'movement_effect' not in target['param']: st['movement_effect']=None
            st.update(copy.deepcopy(target['param']))
            for key in EFFECT_KEYS.values():
                if key in target['param']: st[key+'_time']=0
            if not st['active']:
                st['partial']=list(set(st.get('partial',[])) | set(target['channel']))
                if target['param']:
                    roles=set(st.get('partial_motion',[]))
                    for axis,keys in [('Pan',{'pan','width','pattern','speed'}),('Tilt',{'tilt','height','pattern','speed'})]:
                        if keys & target['param'].keys(): roles.update([axis,axis+' Fine'])
                    st['partial_motion']=list(roles)
        states.update(wled_updates)
        return bool(dmx_targets or wled_updates)


    def release_flashes(self,event=None,include_api=True):
        if event is not None: self.release_preset_flash('mouse')
        elif include_api: self.release_preset_flash()
        else:
            for source in list(self.preset_flash):
                if not source.startswith('api:'): self.release_preset_flash(source)
        for (i,j),(_,release,b) in list(self.flashes.items()):
            if release is not None:
                st=self.fixture_state(i); st['active']=True; st['values'][j]=round(release); self.mark_player_manual()
            if b.winfo_exists(): b.configure(fg_color=theme.BUTTON)
        self.flashes.clear()


    def check_flash_focus(self,event=None):
        self.after_idle(lambda: self.release_flashes(include_api=False) if self.focus_displayof() is None else None)


    def choose_channel(self,i,j,v):
        self.set_channel(i,j,v)


    def aim_room_target(self,fixture_ids,target):
        """One-shot manual motion update, subject to normal output priorities."""
        room=room_plan(self.data)
        target=(number(target[0],0,room['width']),number(target[1],0,room['depth']),number(target[2],0,30))
        selected=set(fixture_ids)
        updates=[]; skipped=[]
        for i,f in enumerate(self.data['fixtures']):
            if f['id'] not in selected: continue
            model=self.data['models'][f['model']]
            calibration=fixture_calibration(room,f,model)
            if calibration is None:
                skipped.append((f['name'],'Mangler gyldig kalibrering')); continue
            current=current_physical(f,model,self.frames)
            result=solutions(calibration,target,current)
            if result is None:
                skipped.append((f['name'],'Målet er utenfor armaturets vinkelområde')); continue
            updates.append((i,f,model,result))
        if updates:
            self.stop_playback()
            for i,f,model,result in updates:
                apply_aim_state(self.fixture_state(i),f,model,result)
            self.mark_player_manual()
        return dict(applied=[f['id'] for _,f,_,_ in updates], skipped=skipped)

    def head_param(self,i,k,v):
        self.stop_playback()
        s=self.fixture_state(i); s[k]=v; s['active']=True; self.mark_player_manual()
        if k=='pattern': s['movement_effect']=None


    def all_pattern(self,v):
        for i,f in enumerate(self.data['fixtures']):
            if v in patterns(self.data['models'][f['model']]): self.head_param(i,'pattern',v)


    def stop_all(self):self.all_pattern('Statisk')


    def set_channel(self,i,j,v):
        self.stop_playback()
        s=self.fixture_state(i); s.get('raw',{}).pop(str(j),None); s['active']=True; s['values'][j]=round(v); self.mark_player_manual()


    def set_param(self,k,v):
        for i in self.selected:s=self.fixture_state(i); s[k]=v; s['active']=True
        if self.selected: self.mark_player_manual()


    def preserve_live_off_values(self,model_name,old_model,new_model):
        """Off-value edits affect subsequent resets, not currently active output."""
        changed={j for j,(old,new) in enumerate(zip(old_model,new_model))
                 if old['off']!=new['off'] and old['role'] not in ('Pan','Pan Fine','Tilt','Tilt Fine')}
        if not changed: return
        # A held sequence has its own prepared snapshot/restore states.
        state_maps=[self.states]
        if self.playback is not None:
            state_maps.append(self.playback['previous_states'])
        if self.sequence_takeover is not None:
            state_maps.append(self.sequence_takeover['states'])
            state_maps.extend(st for _,_,st in self.sequence_takeover['steps'] if 'preset' not in st)
        for states in state_maps:
            for i,f in enumerate(self.data['fixtures']):
                if f['model']!=model_name or i not in states: continue
                st=states[i]
                if not st.get('active') and not st.get('partial'): continue
                for j in changed:
                    c=old_model[j]
                    v=next((ctrl.get('button_off',c['off']) for ctrl in controls(c)
                            if ctrl.get('control')=='Toggle'),c['off'])
                    st.setdefault('values',{}).setdefault(j,v)

    def fixture_off_state(self,model):
        """Build the editable off-state shared by individual reset and ALT AV."""
        values={j:model_reset_value(c) for j,c in enumerate(model)}
        state=self.scene_zero_state(model)
        state.update(active=True,values=values)
        # Pan/Tilt use the same logical centre as the manual sliders.
        # Combine the two bytes before applying fixture-specific inversion
        # in motion_position(). This keeps the exact fine byte, not an
        # approximation obtained by rounding a coarse slider value.
        for axis in ('Pan','Tilt'):
            coarse=next((j for j,c in enumerate(model) if c['role']==axis),None)
            fine=next((j for j,c in enumerate(model) if c['role']==axis+' Fine'),None)
            if coarse is None and fine is None: continue
            a=values.get(coarse,0)
            center=float(a) if fine is None else (a*256+values[fine])/257.
            state[axis.lower()]=center
        return state


    def reset_fixture(self,key):
        """Reset only the requested fixture's base state to its model Av-verdi.

        Flash and Takeover retain their existing output priority. Standard
        playback stops, just as for a manual slider edit, without restoring
        or zeroing the other fixtures.
        """
        if key.startswith('dmx:'):
            found=next(((i,f) for i,f in enumerate(self.data['fixtures'])
                        if 'dmx:'+f['id']==key),None)
            if found is None: return False
            i,f=found; model=self.data['models'][f['model']]
            try: state=self.fixture_off_state(model)
            except ValueError as e: return self.error(e)
            test=getattr(self,'effect_test',None)
            if test and test.get('index')==i: self.stop_effect_test()
            self.stop_playback()
            self.states[i]=state
            # A still-held local Flash remains visible until release, but an
            # old configured release value must not undo this newer reset.
            for ind,(value,release,button) in list(self.flashes.items()):
                if ind[0]==i and release is not None:
                    self.flashes[ind]=(value,None,button)
            name=f['name']
        elif key.startswith('wled:'):
            device=next((d for d in self.data.get('wled_devices',[]) if wled_key(d)==key),None)
            if device is None: return False
            # WLED has no DMX model. Turn that device off, preserving its
            # brightness, segment layout, colours and effects for later use.
            reason=self.wled_unavailable(device)
            if reason:
                self.playback_message(f"{device['name']}: {reason}")
                return False
            self.stop_playback()
            self.states[key]['on']=False
            name=device['name']
        else: return False
        self.player_source=('manual','Manuelt lysoppsett',name+' nullstilt')
        self.playback_message(name+' nullstilt')
        return True


    def prepare_off_output(self,use_model_defaults=True):
        """Build the same editable off-state for startup and ALT AV.

        No UI callbacks, publication, or transport startup occur here.
        """
        previous=self.states; self.states={}
        warnings=[]
        if use_model_defaults:
            for i,f in enumerate(self.data['fixtures']):
                try:
                    self.states[i]=self.fixture_off_state(self.data['models'][f['model']])
                except (ValueError,KeyError,TypeError) as exc:
                    # A malformed model must not keep other lights running.
                    warnings.append(f"{f.get('name','Armatur')}: {exc}")
        for device in self.data.get('wled_devices',[]):
            key=wled_key(device); state=copy.deepcopy(previous.get(key,{})); state['on']=False
            self.states[key]=state
        self.frames={u:bytearray(512) for u in range(1,9)}
        if use_model_defaults:
            self.render_states(self.states,self.frames,0.,{})
        return warnings


    def initialize_startup_off(self):
        """Initialize the first output frames before starting any DMX worker."""
        warnings=self.prepare_off_output()
        detail='Oppstart · DMX: modellens Av-verdier · WLED: av'
        if warnings: detail+=' · '+self.scene_note_text(warnings)
        self.player_source=('blackout','ALT AV',detail)
        self.playback_text='Oppstart: alle armaturer satt til Av-verdi'+(
            ' · '+self.scene_note_text(warnings) if warnings else '')


    def zero(self,use_model_defaults=True):
        """ALT AV stops all overlays and applies every fixture's off-state.

        Project import explicitly requests literal zero to retain the former
        transition behaviour when replacing the patched fixture layout.
        """
        self.stop_effect_test()
        self.stop_sequence_takeover()
        self.stop_playback(); self.release_flashes()
        warnings=self.prepare_off_output(use_model_defaults)
        for device in self.data.get('wled_devices',[]):
            key=wled_key(device)
            worker=self.wled_workers.get(key)
            if worker is not None:worker.publish(self.states[key])
        self.dmx_output.publish(self.frames[1])
        artnet=getattr(self,'artnet_output',None)
        if artnet is not None: artnet.publish(self.frames)
        if use_model_defaults:
            detail='DMX: modellens Av-verdier · WLED: av'
            if warnings: detail+=' · '+self.scene_note_text(warnings)
            self.player_source=('blackout','ALT AV',detail)
            self.playback_message('Alle armaturer satt til Av-verdi'+(' · '+self.scene_note_text(warnings) if warnings else ''))
        else:
            self.player_source=('blackout','Alt lys slått av','DMX- og WLED-utgang nullstilt')
            self.playback_message('Alle DMX- og WLED-armaturer slått av')


    def raw_channel(self,i,j,v):
        if not self.dev_mode: return
        self.stop_playback()
        self.fixture_state(i).setdefault('raw',{})[str(j)]=max(0,min(255,round(float(v))))
        self.mark_player_manual()


    def release_raw(self,i,j=None):
        if not self.dev_mode: return
        raw=self.fixture_state(i).setdefault('raw',{})
        if j is None:
            if raw: self.mark_player_manual()
            raw.clear()
        elif str(j) in raw:
            raw.pop(str(j)); self.mark_player_manual()


    def motion_position(self,s,f,dt):
        s['phase']=(s['phase']+dt*s['speed']*2*math.pi)%(2*math.pi); t=s['phase']; p=s['pattern']; x=y=0
        if p in ['Sirkel','Åttetall','Horisontalt sveip']:x=math.cos(t)
        if p in ['Sirkel','Åttetall','Vertikalt sveip']:y=math.sin(t*(2 if p=='Åttetall' else 1))
        if p=='Random':
            s['elapsed']+=dt*s['speed'];
            if s['elapsed']>=1:s['elapsed']=0;s['target']=(random.uniform(-1,1),random.uniform(-1,1))
            s['random']=tuple(a+(b-a)*min(1,dt*3) for a,b in zip(s['random'],s['target'])); x,y=s['random']
        pos=[max(0,min(255,s['pan']+s['width']*x)),max(0,min(255,s['tilt']+s['height']*y))]; pos=[255-v if f.get('invert_'+axis) else v for v,axis in zip(pos,['pan','tilt'])]
        return pos


    def render_states(self,states,frames,dt,flashes):
        for i,f in enumerate(self.data['fixtures']):
            s=states.get(i)
            if s is None: continue
            if not s['active'] and not any(s.get(k) for k in EFFECT_KEYS.values()) and not s.get('partial') and not s.get('partial_motion') and not s.get('raw') and not any(k[0]==i for k in flashes):continue
            pos=self.motion_position(s,f,dt)
            s['base_position']=list(pos); s['position']=pos
            model=self.data['models'][f['model']]; effects={}
            for kind,key in EFFECT_KEYS.items():
                if s.get(key):
                    s[key+'_time']=s.get(key+'_time',0)+dt
                    effects.update(effect_values(s[key],model,f,s,s[key+'_time'],kind))
            for axis in ('Pan','Tilt'):
                coarse=next((j for j,c in enumerate(model) if c['role']==axis),None); fine=next((j for j,c in enumerate(model) if c['role']==axis+' Fine'),None)
                if coarse in effects: pos[axis=='Tilt']=(effects[coarse]*256+effects.get(fine,0))/65535*255 if fine is not None else effects[coarse]
            for j,c in enumerate(self.data['models'][f['model']]):
                role=c['role']; v=s['values'].get(j,next((x['button_off'] for x in controls(c) if x.get('control')=='Toggle'),c['off']))
                if role in ['Pan','Pan Fine','Tilt','Tilt Fine']:
                    q=round(pos[role.startswith('Tilt')]/255*65535); v=q%256 if role.endswith('Fine') else q//256
                if not s['active'] and not (str(j) in s.get('partial',[]) or role in s.get('partial_motion',[])): v=0
                if j in effects: v=effects[j]
                if str(j) in s.get('raw',{}): v=s['raw'][str(j)]
                if (i,j) in flashes: v=flashes[i,j][0]
                frames[f['universe']][f['address']-1+j]=max(0,min(255,int(v)))


    def tick(self):
        if self.closing: return
        self.api_tick()
        self.advance_playback()
        now=time.monotonic(); dt=min(.1,now-self.last); self.last=now; self.frames={u:bytearray(512) for u in range(1,9)}
        for i in range(len(self.data['fixtures'])): self.fixture_state(i)
        self.render_states(self.states,self.frames,dt,self.flashes)
        self.advance_sequence_takeover()
        if self.sequence_takeover is not None:
            self.frames={u:bytearray(512) for u in range(1,9)}
            self.render_states(self.sequence_takeover['states'],self.frames,dt,{})
        else:
            self.apply_effect_test(dt)
            self.apply_takeover(dt)
        self.dmx_output.publish(self.frames[1])
        artnet=getattr(self,'artnet_output',None)
        if artnet is not None: artnet.publish(self.frames)
        self.update_wled()
        status = self.dmx_output.get_status()
        if status!=getattr(self,'dmx_status_cache',None):
            self.dmx_status.configure(text=status, text_color=theme.SUCCESS_TEXT if status.startswith("uDMX tilkoblet") else theme.WARNING_TEXT)
            self.dmx_status_cache=status
        if now>=getattr(self,'monitor_refresh_time',0):
            self.monitor_refresh_time=now+.10
            for label, selector in ((self.monitor,getattr(self,'universe',None)),(self.external_monitor,self.external_universe)):
                if label is not None and label.winfo_exists():
                    b=self.frames[int(selector.get())]
                    label.configure(text='\n'.join('  '.join(f'{j+1:03}: {b[j]:03}' for j in range(k,k+8)) for k in range(0,512,8)))
        self.after(25,self.tick)


    def api_button(self,name,kind=None,web=False):
        if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',name):
            raise ValueError('Oppgi knappens API-/webnavn')
        scope='web_enabled' if web else 'api_enabled'
        matches=[b for b in self.data['show_buttons'] if (b.get('api_enabled') is True or b.get('web_enabled') is True) and isinstance(b.get('api_name'),str) and b['api_name'].casefold()==name.casefold()]
        if len(matches)!=1 or matches[0].get(scope) is not True: raise ValueError('Ukjent, deaktivert eller duplisert knapp')
        b=matches[0]
        if 'preset' in b:
            actual={'Trigger':'trigger','Flash':'flash'}.get(b.get('mode','Trigger'))
        else:
            actual='sequence' if b.get('steps') else None
        if actual is None or (kind is not None and actual!=kind): raise ValueError('API-/webnavnet har feil knappetype')
        return b,actual


    def start_api_server(self):
        if SIMULATE and self.api_config["host"]!="127.0.0.1": raise ValueError("Bruk 127.0.0.1 i simulering")
        if self.api_server is not None: return
        server=ApiServer(self.api_config)
        server.start()
        self.api_server=server; self.api_error=''; self.api_status_cache=None


    def stop_api_server(self,stop_sequences=True):
        server=self.api_server; self.api_server=None
        if server is not None: server.stop()
        for source in list(self.preset_flash):
            if source.startswith('api:') and not self.preset_flash[source].get('api_web'): self.release_preset_flash(source)
        if stop_sequences:
            if self.playback and self.playback.get('api_run_id') and not self.playback.get('api_web'): self.stop_playback(restore=True)
            if self.sequence_takeover and self.sequence_takeover.get('api_run_id') and not self.sequence_takeover.get('api_web'): self.stop_sequence_takeover()
        self.api_status_cache=None


    def start_web_server(self):
        if SIMULATE and self.web_config["host"]!="127.0.0.1": raise ValueError("Bruk 127.0.0.1 i simulering")
        if self.web_server is not None: return
        self.web_qr_prefill_supported=install_web_qr_prefill()
        server=WebControlServer(self.web_config)
        server.start()
        self.web_server=server; self.web_error=''; self.api_status_cache=None


    def stop_web_server(self,stop_sequences=True):
        server=self.web_server; self.web_server=None
        if server is not None: server.stop()
        for source,flash in list(self.preset_flash.items()):
            if flash.get('api_web'): self.release_preset_flash(source)
        self.web_press_versions.clear()
        if stop_sequences:
            if self.playback and self.playback.get('api_web'): self.stop_playback(restore=True)
            if self.sequence_takeover and self.sequence_takeover.get('api_web'): self.stop_sequence_takeover()
        self.api_status_cache=None


    def web_status_text(self):
        if self.web_server is not None: return f"Web: port {self.web_config['port']}"
        return 'Web av' if not self.web_error else 'Web-feil: '+self.web_error


    def api_status_text(self):
        if self.api_server is not None:
            n=sum(source.startswith('api:') and not flash.get('api_web') for source,flash in self.preset_flash.items())
            return f"API: {self.api_config['host']}:{self.api_config['port']}"+(f" · {n} Flash aktiv" if n else '')
        return 'API av' if not self.api_error else 'API-feil: '+self.api_error


    def api_status(self):
        runs=[]
        for p,takeover in ((self.playback,False),(self.sequence_takeover,True)):
            if p is None: continue
            runs.append(dict(name=p['name'] if takeover else p['button']['name'],api_name=p.get('api_name'),run_id=p.get('api_run_id'),takeover=takeover,step=p['index']))
        return dict(success=True,sequences=runs,takeover=self.sequence_takeover is not None,
                    flashes=[dict(name=f.get('api_name'),level=f['level'],output_active=self.sequence_takeover is None and bool(f['targets'] or f['wled_targets']),warnings=list(f.get('notes',[])))
                             for source,f in self.preset_flash.items() if source.startswith('api:')],
                    status=getattr(self,'playback_text',''))


    def api_validate_sequence(self,b):
        # Local, TCP and web buttons use the same validation and missing-fixture policy.
        self.prepare_sequence_steps(b,takeover=bool(b.get('sequence_takeover',b.get('scene_takeover',False))))


    def api_command(self,session,request,web=False):
        action=request.get('action')
        if action=='activate_preset': action='trigger_preset'  # Compatibility alias; same button permissions.
        if web and action not in ('get_buttons','start_sequence','stop_sequence','trigger_preset','flash_on','flash_off'):
            raise ValueError('Kommando er ikke tilgjengelig på web')
        if action=='get_buttons':
            buttons=[]
            for b in self.data['show_buttons']:
                if not b.get('web_enabled' if web else 'api_enabled'): continue
                try: item,kind=self.api_button(b.get('api_name'),web=web)
                except ValueError: continue
                if item is not b: continue
                button=dict(name=b['api_name'],label=b['name'],type=kind)
                if kind=='flash': button['takeover']=b.get('takeover',0)
                elif kind=='sequence': button.update(takeover=b.get('sequence_takeover',b.get('scene_takeover',False)),loop=b.get('loop',False))
                buttons.append(button)
            if web:
                for button in buttons:
                    definition,_=self.api_button(button['name'],web=True)
                    button['color']=definition.get('color',theme.WEB_BUTTON)
                    if button['type']=='sequence':
                        running=next((p for p in (self.playback,self.sequence_takeover) if p and str(p.get('api_name','')).casefold()==button['name'].casefold()),None)
                        button['running']=running is not None
                        button['run_id']=running.get('api_run_id') if running and running.get('api_web') else None
                return dict(success=True,buttons=buttons,takeover=self.sequence_takeover is not None)
            return dict(success=True,buttons=buttons)
        if action=='get_status': return self.api_status()
        if action=='trigger_preset':
            b,_=self.api_button(request.get('name'),'trigger',web=web)
            if not self.activate_preset(b['preset'],show=True,raise_errors=True):
                raise ValueError('Makro kunne ikke aktiveres')
            return dict(success=True,name=b['api_name'])
        if action=='start_sequence':
            b,_=self.api_button(request.get('name'),'sequence',web=web)
            self.api_validate_sequence(b)
            if not self.start_playback(b,raise_errors=True): raise ValueError(getattr(self,'playback_text','Sekvensen kunne ikke startes'))
            takeover=b.get('sequence_takeover',b.get('scene_takeover',False))
            current=self.sequence_takeover if takeover else self.playback
            run_id=uuid.uuid4().hex
            current.update(api_run_id=run_id,api_name=b['api_name'],api_web=web,api_owner=session if web else None)
            return dict(success=True,name=b['api_name'],run_id=run_id,takeover=bool(takeover))
        if action=='stop_sequence':
            # An old API stop request must never stop a locally started sequence.
            name=request.get('name'); run_id=request.get('run_id')
            if name is not None and not isinstance(name,str): raise ValueError('Ugyldig API-navn')
            if run_id is not None and not isinstance(run_id,str): raise ValueError('Ugyldig run_id')
            if web:
                self.api_button(name,'sequence',web=True)
                if not run_id: raise ValueError('Webstopp krever avspillings-ID')
            stopped=[]
            for p,takeover in ((self.playback,False),(self.sequence_takeover,True)):
                if not p or not p.get('api_run_id'): continue
                if web and not p.get('api_web'): continue
                if name is not None and name.casefold()!=p.get('api_name','').casefold(): continue
                if run_id is not None and run_id!=p['api_run_id']: continue
                stopped.append(p['api_run_id'])
                if takeover: self.stop_sequence_takeover()
                else: self.stop_playback(restore=True)
            return dict(success=True,stopped=stopped)
        if action in ('flash_on','flash_off'):
            name=request.get('name')
            if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',name): raise ValueError('Oppgi Flash-knappens API-navn')
            source='api:'+('web:' if web else 'tcp:')+session+':'+name.casefold()
            if web:
                if action=='flash_on' or source not in self.web_press_versions: self.api_button(name,'flash',web=True)
                press=request.get('press')
                if type(press) is not int or not 1<=press<=2**31-1: raise ValueError('Ugyldig Flash-trykk')
                old=self.web_press_versions.get(source)
                if old and (press<old[0] or (press==old[0] and old[1] and action=='flash_on')):
                    return dict(success=True,released=False,output_active=False) if action=='flash_off' else dict(success=False,error='Flash-trykket er allerede frigitt')
                if not old and len(self.web_press_versions)>=2048: raise ValueError('For mange Flash-trykk')
                if old and press>old[0]: self.release_preset_flash(source)
                self.web_press_versions[source]=(press,action=='flash_off',time.monotonic()+120)
            if action=='flash_off':
                active=source in self.preset_flash; self.release_preset_flash(source)
                return dict(success=True,released=active)
            b,_=self.api_button(name,'flash',web=web)
            hold=3 if web else request.get('hold_seconds',10)
            if type(hold) not in (float,int) or not math.isfinite(hold) or not .1<=hold<=60: raise ValueError('hold_seconds må være mellom 0,1 og 60')
            level=int(b.get('takeover',0))
            if not 0<=level<=4: raise ValueError('Ugyldig Takeover-level')
            current=self.preset_flash.get(source)
            preset=self.data['presets'].get(b['preset'])
            if current and (current.get('api_definition')!=b or current.get('api_preset')!=preset):
                self.release_preset_flash(source); current=None
            if current is None:
                self.start_preset_flash(source,b['preset'],None,b.get('color',theme.BUTTON),level,raise_errors=True)
            self.preset_flash[source].update(display_name=b['name'],api_session=session,api_web=web,api_name=b['api_name'],api_deadline=time.monotonic()+hold,api_definition=copy.deepcopy(b),api_preset=copy.deepcopy(preset))
            flash=self.preset_flash[source]
            return dict(success=True,name=b['api_name'],hold_seconds=hold,
                        output_active=self.sequence_takeover is None and bool(flash['targets'] or flash['wled_targets']),
                        warnings=list(flash.get('notes',[])))
        raise ValueError('Ukjent API-kommando')


    def api_tick(self):
        for server,web in ((self.api_server,False),(self.web_server,True)):
            if server is None: continue
            started=time.monotonic()
            for _ in range(4):
                if time.monotonic()-started>.008: break
                try: session,request,future=server.commands.get_nowait()
                except queue.Empty: break
                if not future.set_running_or_notify_cancel(): continue
                if not server.connected(session):
                    future.set_result(dict(success=False,error='Forbindelsen er lukket')); continue
                try: result=self.api_command(session,request,web=web)
                except Exception as e: result=dict(success=False,error=str(e))
                future.set_result(result)
        for p,takeover in ((self.playback,False),(self.sequence_takeover,True)):
            if p and p.get('api_web'):
                try: self.api_button(p.get('api_name'),'sequence',web=True)
                except ValueError:
                    if takeover: self.stop_sequence_takeover()
                    else: self.stop_playback(restore=True)
        now=time.monotonic()
        for source,version in list(self.web_press_versions.items()):
            if now>=version[2]: self.web_press_versions.pop(source,None)
        active_names=set()
        for source,flash in list(self.preset_flash.items()):
            if not source.startswith('api:'): continue
            web=bool(flash.get('api_web'))
            server=self.web_server if web else self.api_server
            try:
                b,_=self.api_button(flash['api_name'],'flash',web=web)
                valid=(server is not None and server.connected(flash['api_session']) and now<flash['api_deadline']
                       and b==flash['api_definition'] and self.data['presets'].get(b['preset'])==flash['api_preset'])
            except (ValueError,KeyError,TypeError): valid=False
            if not valid: self.release_preset_flash(source)
            else: active_names.add(flash['api_name'].casefold())
        for alias,(button,color) in list(self.api_flash_cards.items()):
            if not button.winfo_exists(): continue
            local=any(x.get('button') is button for x in self.preset_flash.values())
            wanted=theme.SUCCESS if local or (alias in active_names and self.sequence_takeover is None) else color
            if button.cget('fg_color')!=wanted: button.configure(fg_color=wanted)
        text=self.api_status_text()+'\n'+self.web_status_text()
        if text!=self.api_status_cache:
            self.api_status_cache=text; self.api_nav_status.configure(text=text)


