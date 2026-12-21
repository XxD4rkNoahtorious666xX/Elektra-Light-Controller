"""Read-only channel catalog and filters; no Qt or DMX output dependencies."""
from dataclasses import dataclass

@dataclass(frozen=True)
class Channel:
    fixture_index: int
    index: int
    fixture_id: str
    fixture_name: str
    model: str
    universe: int
    address: int
    name: str
    role: str
    group: str

    @property
    def key(self):
        return self.fixture_index, self.index

    @property
    def address_label(self):
        return f'U{self.universe}:{self.address:03}'

    @property
    def channel_label(self):
        return f'{self.index+1:02}  {self.name}'

    @property
    def search_text(self):
        return ' '.join((self.address_label, str(self.address), str(self.index+1),
                         self.fixture_name, self.model, self.name, self.role, self.group)).casefold()


def catalog(data):
    result=[]
    for i,f in enumerate(data['fixtures']):
        for j,c in enumerate(data['models'][f['model']]):
            role=c['role']
            result.append(Channel(i,j,f['id'],f['name'],f['model'],f['universe'],
                                  f['address']+j,str(c.get('name','')).strip() or role,
                                  role,str(c.get('rgb_group') or '')))
    return tuple(sorted(result,key=lambda r:(r.universe,r.address,r.fixture_index,r.index)))


def channel_values(rows,frames,states):
    """Return (final output, base manual override or None), without mutating states."""
    result={}
    for r in rows:
        frame=frames.get(r.universe,())
        live=frame[r.address-1] if 1<=r.address<=len(frame) else 0
        raw=states.get(r.fixture_index,{}).get('raw',{})
        result[r.key]=(int(live),raw.get(str(r.index)))
    return result


def filter_channels(rows,values,universe=None,fixture=None,query='',manual_only=False):
    words=query.casefold().split()
    return tuple(r for r in rows if
                 (universe is None or r.universe==universe) and
                 (fixture is None or r.fixture_index==fixture) and
                 (not manual_only or values.get(r.key,(0,None))[1] is not None) and
                 all(word in r.search_text for word in words))


def manual_counts(rows,values):
    counts={}
    for r in rows:
        if values.get(r.key,(0,None))[1] is not None:
            counts[r.fixture_index]=counts.get(r.fixture_index,0)+1
    return counts


@dataclass(frozen=True)
class FixtureSection:
    fixture_index: int
    fixture_name: str
    model: str
    universe: int
    start: int
    end: int
    visible_count: int
    total_count: int

    @property
    def address_range(self):
        return f'{self.start:03}' if self.start==self.end else f'{self.start:03}–{self.end:03}'

    @property
    def detail(self):
        count=str(self.total_count) if self.visible_count==self.total_count else f'{self.visible_count}/{self.total_count}'
        return f'{self.model}  ·  Univers {self.universe}  ·  DMX {self.address_range}  ·  {count} kanaler'


def grouped_rows(all_channels, visible_channels):
    """Insert one fixture heading per visible fixture, preserving local order.

    Headers retain the full fixture address range while filters hide channels.
    Overlapping fixtures do not split into several visually interleaved groups.
    """
    full={}
    for row in all_channels:full.setdefault(row.fixture_index,[]).append(row)
    groups={}
    for row in visible_channels:groups.setdefault(row.fixture_index,[]).append(row)
    result=[]
    for idx,channels in sorted(groups.items(),key=lambda item:(
            full[item[0]][0].universe,min(r.address for r in full[item[0]]),item[0])):
        rows=full[idx];first=rows[0]
        result.append(FixtureSection(idx,first.fixture_name,first.model,first.universe,
                                    min(r.address for r in rows),max(r.address for r in rows),
                                    len(channels),len(rows)))
        result.extend(sorted(channels,key=lambda r:r.index))
    return tuple(result)
