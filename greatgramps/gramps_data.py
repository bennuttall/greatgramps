import re
from datetime import date
from pathlib import Path

from gramps.plugins.db.dbapi.sqlite import SQLite
from gramps.gen.db import DBMODE_R
from gramps.gen.lib import AttributeType
from gramps.gen.lib.eventtype import EventType
from gramps.gen.utils.alive import probably_alive
from gramps.gen.utils.file import media_path, media_path_full
from gramps.gen.utils.place import conv_lat_lon


def event_url_slug(gramps_id):
    """Convert event gramps_id to a URL/filesystem-safe slug."""
    return re.sub(r'[^\w-]', '_', gramps_id).strip('_') or gramps_id


_media_base_warned = set()


def _resolve_media_path(db, path, db_path):
    """The full path of a media file, found the way Gramps finds it.

    A relative path is relative to the tree's base media path, which may itself be relative to the
    tree's directory or contain ``~`` and environment variables. If the file is not there, the tree's
    directory is tried too, e.g. when the base path was set on another computer. Backslashes in
    relative paths, from Gramps on Windows, are treated as directory separators.
    """
    full = Path(media_path_full(db, path))
    if full.is_file() or Path(path).is_absolute():
        return full
    if '\\' in path:
        # Gramps on Windows stores relative paths with backslashes
        path = path.replace('\\', '/')
        full = Path(media_path_full(db, path))
        if full.is_file():
            return full
    fallback = Path(db_path) / path
    if not fallback.is_file():
        return full
    setting = db.get_mediapath()
    if setting not in _media_base_warned:
        _media_base_warned.add(setting)
        base = f"the tree's base media path, {setting}" if setting else (
            f"{media_path(db)}, which Gramps uses when no base media path is set")
        print(f"  WARNING: media files were not found in {base}, so "
              f"the tree's directory is being used. To fix this, in Gramps set the base path for "
              f"relative media paths (in Preferences) to the right directory, or to '.' for the "
              f"tree's directory")
    return fallback


def open_db(db_path):
    print(f"Opening Gramps database: {db_path}")
    db = SQLite()
    db.load(str(db_path), mode=DBMODE_R)
    return db


def event_role(eref):
    """The role a person has in an event, or None when it is their own (primary) event.

    Non-primary roles come from e.g. the Gramps forms addon, which links the informant on a
    death certificate to the deceased's Death event, and the parents and informant on a birth
    certificate to the child's Birth event.
    """
    role = eref.get_role()
    return None if role.is_primary() else str(role)


def get_event(db, person, event_type):
    """A person's own event of the given type, or None.

    Only references where the person has the primary role count, so an event they merely took
    part in (e.g. as informant on a parent's death) is never mistaken for their own. Gramps's
    designated birth and death references are preferred when they are consistent.
    """
    if event_type == EventType.BIRTH:
        ref = person.get_birth_ref()
    elif event_type == EventType.DEATH:
        ref = person.get_death_ref()
    else:
        ref = None
    if ref and ref.get_role().is_primary():
        event = db.get_event_from_handle(ref.get_reference_handle())
        if event and event.get_type() == event_type:
            return event
    for eref in person.get_event_ref_list():
        if not eref.get_role().is_primary():
            continue
        event = db.get_event_from_handle(eref.get_reference_handle())
        if event.get_type() == event_type:
            return event
    return None


def primary_person(db, event):
    """The person whose own event this is (primary role), or None."""
    for _, handle in db.find_backlink_handles(event.get_handle(), include_classes=['Person']):
        person = db.get_person_from_handle(handle)
        for eref in person.get_event_ref_list():
            if eref.get_reference_handle() == event.get_handle() and eref.get_role().is_primary():
                return person
    return None


def get_year(event):
    if event is None:
        return None
    year = event.get_date_object().get_year()
    return year if year else None


def get_ymd(event):
    """Returns an event's date as a (year, month, day) tuple with 0 for unknown parts, or None."""
    if not event:
        return None
    ymd = event.get_date_object().get_ymd()
    return ymd if ymd[0] else None


def calculate_age(birth, other, assume_before_birthday=True):
    """Age in whole years at date `other` for someone born on `birth`.

    Both are (year, month, day) tuples with 0 for unknown parts. When the dates are
    precise enough to tell whether the birthday has passed, the exact age is returned.
    Otherwise the year difference is used, minus one if `assume_before_birthday`.
    """
    if not birth or not other or not birth[0] or not other[0]:
        return None
    by, bm, bd = birth
    oy, om, od = other
    age = oy - by
    if bm and om:
        if om != bm:
            return max(0, age - (om < bm))
        if bd and od:
            return max(0, age - (od < bd))
    return max(0, age - 1) if assume_before_birthday else max(0, age)


def get_place_name(db, event):
    if event is None:
        return None
    place_handle = event.get_place_handle()
    if not place_handle:
        return None
    place = db.get_place_from_handle(place_handle)
    return place.get_name().get_value() if place else None


def _alt_names(db, person, primary_name):
    result = []
    seen_surnames = {primary_name.get_surname()}
    for n in person.get_alternate_names():
        entry = {
            'given': n.get_first_name(),
            'surname': n.get_surname(),
            'full_name': f'{n.get_first_name()} {n.get_surname()}'.strip(),
            'type': str(n.get_type()),
        }
        result.append(entry)
        seen_surnames.add(n.get_surname())
    if person.get_gender() != FEMALE:
        return result
    for fam_handle in person.get_family_handle_list():
        family = db.get_family_from_handle(fam_handle)
        if int(family.get_relationship()) not in (0, 2):  # married or civil union only
            continue
        spouse_handle = family.get_father_handle()
        if not spouse_handle or spouse_handle == person.get_handle():
            continue
        spouse = db.get_person_from_handle(spouse_handle)
        if not spouse:
            continue
        spouse_surname = spouse.get_primary_name().get_surname()
        if spouse_surname and spouse_surname not in seen_surnames:
            result.append({
                'given': '',
                'surname': spouse_surname,
                'full_name': spouse_surname,
                'type': 'Married Name',
            })
            seen_surnames.add(spouse_surname)
    return result


GRAVE_URL_TYPE = 'Find a Grave'


def get_grave_url(person):
    """Return the person's Find a Grave URL, matching the URL type case-insensitively."""
    return next(
        (u.get_path() for u in person.get_url_list() if str(u.get_type()).lower() == GRAVE_URL_TYPE.lower()),
        None,
    )


def person_data(db, person):
    birth = get_event(db, person, EventType.BIRTH)
    death = get_event(db, person, EventType.DEATH)
    name = person.get_primary_name()
    urls = {str(u.get_type()): u.get_path() for u in person.get_url_list()}
    grave_url = get_grave_url(person)
    tag_names = sorted(db.get_tag_from_handle(h).get_name() for h in person.get_tag_list())
    birth_date = get_ymd(birth)
    death_date = get_ymd(death)
    is_living = probably_alive(person, db)
    today = date.today()
    return {
        'gramps_id': person.get_gramps_id(),
        'given': name.get_first_name(),
        'surname': name.get_surname(),
        'full_name': f'{name.get_first_name()} {name.get_surname()}'.strip() or '[Unknown]',
        'birth_year': get_year(birth),
        'birth_date': birth_date,
        'birth_place': get_place_name(db, birth),
        'death_year': get_year(death),
        'death_date': death_date,
        'death_place': get_place_name(db, death),
        'age': calculate_age(birth_date, (today.year, today.month, today.day)) if is_living else None,
        'death_age': calculate_age(birth_date, death_date, assume_before_birthday=False),
        'gender': person.get_gender(),
        'grave_url': grave_url,
        'ancestry_url': urls.get('Ancestry'),
        'external_links': sorted(
            [{'label': str(u.get_type()), 'url': u.get_path()} for u in person.get_url_list()],
            key=lambda x: (0 if x['label'] == 'Ancestry' else 1, x['label']),
        ),
        'is_living': is_living,
        'alt_names': _alt_names(db, person, name),
        'tags': tag_names,
    }


def get_parents(db, person):
    handles = person.get_parent_family_handle_list()
    if not handles:
        return None, None
    family = db.get_family_from_handle(handles[0])
    father_handle = family.get_father_handle()
    mother_handle = family.get_mother_handle()
    father = db.get_person_from_handle(father_handle) if father_handle else None
    mother = db.get_person_from_handle(mother_handle) if mother_handle else None
    return father, mother


EVENT_TYPE_LABELS = {
    EventType.BIRTH: 'Birth',
    EventType.DEATH: 'Death',
    EventType.BURIAL: 'Burial',
    EventType.CREMATION: 'Cremation',
    EventType.BAPTISM: 'Baptism',
    EventType.CONFIRMATION: 'Confirmation',
    EventType.MARRIAGE: 'Marriage',
    EventType.DIVORCE: 'Divorce',
    EventType.OCCUPATION: 'Occupation',
    EventType.RESIDENCE: 'Residence',
    EventType.CENSUS: 'Census',
    EventType.MILITARY_SERV: 'Military service',
    EventType.EDUCATION: 'Education',
    EventType.GRADUATION: 'Graduation',
    EventType.RETIREMENT: 'Retirement',
}

EVENT_SORT_ORDER = list(EVENT_TYPE_LABELS.keys())


MONTHS = ['', 'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
          'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

MONTH_NAMES = ['', 'January', 'February', 'March', 'April', 'May', 'June',
               'July', 'August', 'September', 'October', 'November', 'December']


def format_date(date_obj):
    if not date_obj or not date_obj.get_year():
        return None
    year = date_obj.get_year()
    month = date_obj.get_month()
    day = date_obj.get_day()
    if day and month:
        return f'{day} {MONTHS[month]} {year}'
    if month:
        return f'{MONTHS[month]} {year}'
    return str(year)


def _event_dict(db, event, birth_date, desc=None, desc_url=None, desc_gender=None, label=None, show_age=True):
    etype = int(event.get_type())
    place_h = event.get_place_handle()
    place_obj = db.get_place_from_handle(place_h) if place_h else None
    date_obj = event.get_date_object()
    event_year = date_obj.get_year() or None
    event_month = date_obj.get_month() or 0
    event_day = date_obj.get_day() or 0
    _post_death = {EventType.BURIAL, EventType.CREMATION, EventType.PROBATE}
    age = calculate_age(birth_date, (event_year, event_month, event_day)) if (show_age and etype not in _post_death) else None
    gid = event.get_gramps_id()
    has_photo = any(
        db.get_media_from_handle(ref.get_reference_handle()).get_mime_type().startswith('image/')
        for ref in event.get_media_list()
    )
    tag_names = {db.get_tag_from_handle(h).get_name() for h in event.get_tag_list()}
    return {
        'gramps_id': gid,
        'url_slug': event_url_slug(gid),
        'type': label or EVENT_TYPE_LABELS.get(etype, str(event.get_type())),
        'sort': EVENT_SORT_ORDER.index(etype) if etype in EVENT_SORT_ORDER else 99,
        'date': format_date(date_obj),
        'year': event_year,
        'month': event_month,
        'day': event_day,
        'place': place_obj.get_name().get_value() if place_obj else None,
        'place_id': place_obj.get_gramps_id() if place_obj else None,
        'description': desc if desc is not None else (event.get_description() or None),
        'description_url': desc_url,
        'description_gender': desc_gender,
        'age': age,
        'has_photo': has_photo,
        'is_interesting': 'Interesting' in tag_names,
        'is_conflict': 'Conflict' in tag_names,
    }


def get_all_events(db, person):
    birth_date = get_ymd(get_event(db, person, EventType.BIRTH))
    grave_url = get_grave_url(person)
    events = []

    # births of the person's own children are listed as "Child born" below, so a parent-role
    # reference to the same event (from a birth certificate form) would be a duplicate
    child_births = set()
    for fam_handle in person.get_family_handle_list():
        family = db.get_family_from_handle(fam_handle)
        for child_ref in family.get_child_ref_list():
            child = db.get_person_from_handle(child_ref.get_reference_handle())
            birth = get_event(db, child, EventType.BIRTH)
            if birth:
                child_births.add(birth.get_handle())

    for eref in person.get_event_ref_list():
        event = db.get_event_from_handle(eref.get_reference_handle())
        etype = int(event.get_type())
        role = event_role(eref)
        if role and event.get_handle() in child_births:
            continue
        if role:
            # someone else's event this person took part in, e.g. informant on a parent's death
            label = f"{EVENT_TYPE_LABELS.get(etype, str(event.get_type()))} ({role.lower()})"
            subject = primary_person(db, event)
            subject_data = person_data(db, subject) if subject else None
            events.append(_event_dict(
                db, event, birth_date, label=label,
                desc=subject_data['full_name'] if subject_data else None,
                desc_url=f"/people/{subject.get_gramps_id()}/" if subject else None,
                desc_gender=subject.get_gender() if subject else None,
            ))
            continue
        is_burial = etype == EventType.BURIAL
        is_birth = etype == EventType.BIRTH
        desc_url = grave_url if is_burial else None
        desc = 'Find a Grave' if (is_burial and grave_url and not event.get_description()) else None
        events.append(_event_dict(db, event, birth_date, desc=desc, desc_url=desc_url, show_age=not is_burial and not is_birth))

    for fam_handle in person.get_family_handle_list():
        family = db.get_family_from_handle(fam_handle)
        is_father = family.get_father_handle() == person.get_handle()
        spouse_h = family.get_mother_handle() if is_father else family.get_father_handle()
        spouse = db.get_person_from_handle(spouse_h) if spouse_h else None
        spouse_name = person_data(db, spouse)['full_name'] if spouse else None
        spouse_url = f'/people/{spouse.get_gramps_id()}/' if spouse else None
        for eref in family.get_event_ref_list():
            event = db.get_event_from_handle(eref.get_reference_handle())
            spouse_gender = spouse.get_gender() if spouse else None
            events.append(_event_dict(db, event, birth_date, desc=spouse_name, desc_url=spouse_url, desc_gender=spouse_gender))

        for child_ref in family.get_child_ref_list():
            child = db.get_person_from_handle(child_ref.get_reference_handle())
            birth = get_event(db, child, EventType.BIRTH)
            if birth:
                child_data = person_data(db, child)
                events.append(_event_dict(
                    db, birth, birth_date,
                    label='Child born',
                    desc=child_data['full_name'],
                    desc_url=f'/people/{child.get_gramps_id()}/',
                    desc_gender=child.get_gender(),
                ))

    _LAST = {'Death': 0, 'Burial': 1, 'Cremation': 1, 'Probate': 1}
    events.sort(key=lambda e: (
        0 if e['type'] == 'Birth' else (2 if e['type'] in _LAST else 1),
        _LAST.get(e['type'], 0),
        e['year'] or 9999,
        e['month'],
        e['day'],
        e['sort'],
    ))
    return events


FAMILY_REL_LABELS = {
    0: 'Married',
    1: 'Unmarried',
    2: 'Civil union',
    3: 'Unknown',
    4: 'Unknown',
}


def get_spouses(db, person):
    spouses = []
    for fam_handle in person.get_family_handle_list():
        family = db.get_family_from_handle(fam_handle)
        is_father = family.get_father_handle() == person.get_handle()
        spouse_handle = family.get_mother_handle() if is_father else family.get_father_handle()
        spouse = db.get_person_from_handle(spouse_handle) if spouse_handle else None
        rel_type = FAMILY_REL_LABELS.get(int(family.get_relationship()), 'Unknown')
        marriage = None
        for eref in family.get_event_ref_list():
            event = db.get_event_from_handle(eref.get_reference_handle())
            if int(event.get_type()) == EventType.MARRIAGE:
                place_h = event.get_place_handle()
                marriage = {
                    'date': format_date(event.get_date_object()),
                    'year': event.get_date_object().get_year() or None,
                    'place': db.get_place_from_handle(place_h).get_name().get_value() if place_h else None,
                }
                break
        spouses.append({
            'person': person_data(db, spouse) if spouse else None,
            'rel_type': rel_type,
            'marriage': marriage,
        })
    return spouses


def get_siblings(db, person):
    gid = person.get_gramps_id()
    my_family_handles = set(person.get_parent_family_handle_list())
    seen = {gid}
    result = []

    for pfh in my_family_handles:
        family = db.get_family_from_handle(pfh)
        for cref in family.get_child_ref_list():
            child = db.get_person_from_handle(cref.get_reference_handle())
            if child and child.get_gramps_id() not in seen:
                seen.add(child.get_gramps_id())
                result.append({**person_data(db, child), 'half_sibling': False})

    my_parent_handles = set()
    for pfh in my_family_handles:
        family = db.get_family_from_handle(pfh)
        if family.get_father_handle():
            my_parent_handles.add(family.get_father_handle())
        if family.get_mother_handle():
            my_parent_handles.add(family.get_mother_handle())

    for parent_handle in my_parent_handles:
        parent = db.get_person_from_handle(parent_handle)
        for fam_handle in parent.get_family_handle_list():
            if fam_handle in my_family_handles:
                continue
            family = db.get_family_from_handle(fam_handle)
            for cref in family.get_child_ref_list():
                child = db.get_person_from_handle(cref.get_reference_handle())
                if child and child.get_gramps_id() not in seen:
                    seen.add(child.get_gramps_id())
                    result.append({**person_data(db, child), 'half_sibling': True})

    result.sort(key=lambda p: p['birth_year'] or 9999)
    return result


def ancestors_with_distances(db, person):
    """Returns {gramps_id: distance} for all ancestors including self (distance 0)."""
    result = {}
    queue = [(person, 0)]
    while queue:
        p, dist = queue.pop(0)
        gid = p.get_gramps_id()
        if gid in result:
            continue
        result[gid] = dist
        father, mother = get_parents(db, p)
        if father:
            queue.append((father, dist + 1))
        if mother:
            queue.append((mother, dist + 1))
    return result


def ancestors_with_ahnentafel(db, person):
    """Returns {gramps_id: ahnentafel_number} for all ancestors including self (1).

    Ahnentafel numbering: subject=1, father=2, mother=3, paternal GF=4,
    paternal GM=5, maternal GF=6, maternal GM=7, etc. Lower numbers are
    more paternal; couples share consecutive numbers (2n, 2n+1).
    """
    result = {}
    queue = [(person, 1)]
    while queue:
        p, num = queue.pop(0)
        gid = p.get_gramps_id()
        if gid in result:
            continue
        result[gid] = num
        father, mother = get_parents(db, p)
        if father:
            queue.append((father, 2 * num))
        if mother:
            queue.append((mother, 2 * num + 1))
    return result


def _ordinal(n):
    return {1: '1st', 2: '2nd', 3: '3rd'}.get(n, f'{n}th')


def _great_prefix(n):
    return 'great-' if n == 1 else f'{_ordinal(n)} great-'


FEMALE, MALE = 0, 1


def relationship_label(u, d, gender=2):
    """Compute relationship label given steps up (u) and steps down (d) from the LCA."""
    g = {FEMALE: 'f', MALE: 'm'}.get(gender, '')

    if u == 0 and d == 0:
        return 'you'

    if d == 0:  # direct ancestor
        if u == 1:
            return {'f': 'mother', 'm': 'father'}.get(g, 'parent')
        if u == 2:
            return {'f': 'grandmother', 'm': 'grandfather'}.get(g, 'grandparent')
        p = _great_prefix(u - 2)
        return {'f': f'{p}grandmother', 'm': f'{p}grandfather'}.get(g, f'{p}grandparent')

    if u == 0:  # direct descendant
        if d == 1:
            return {'f': 'daughter', 'm': 'son'}.get(g, 'child')
        if d == 2:
            return {'f': 'granddaughter', 'm': 'grandson'}.get(g, 'grandchild')
        p = _great_prefix(d - 2)
        return {'f': f'{p}granddaughter', 'm': f'{p}grandson'}.get(g, f'{p}grandchild')

    if u == 1 and d == 1:
        return {'f': 'sister', 'm': 'brother'}.get(g, 'sibling')

    if d == 1:  # aunt/uncle line
        p = '' if u == 2 else _great_prefix(u - 2)
        return {'f': f'{p}aunt', 'm': f'{p}uncle'}.get(g, f'{p}aunt/uncle')

    if u == 1:  # niece/nephew line
        p = '' if d == 2 else _great_prefix(d - 2)
        return {'f': f'{p}niece', 'm': f'{p}nephew'}.get(g, f'{p}niece/nephew')

    # Cousins
    degree = min(u, d) - 1
    removal = abs(u - d)
    label = f'{_ordinal(degree)} cousin'
    if removal == 1:
        label += ' once removed'
    elif removal == 2:
        label += ' twice removed'
    elif removal > 2:
        label += f' {removal} times removed'
    return label


def get_common_ancestors(db, me_ancestors, person):
    """Returns the closest common ancestors of ME and person as a list of gramps IDs.

    All common ancestors sharing the smallest combined distance are returned, so a
    couple who are both common ancestors are listed together. Empty if unrelated.
    """
    other_ancestors = ancestors_with_distances(db, person)
    common = set(me_ancestors) & set(other_ancestors)
    if not common:
        return []
    best = min(me_ancestors[gid] + other_ancestors[gid] for gid in common)
    return sorted(gid for gid in common if me_ancestors[gid] + other_ancestors[gid] == best)


def is_half_sibling(a, b):
    """True if two siblings share no parent family (the rule get_siblings uses)."""
    return not set(a.get_parent_family_handle_list()) & set(b.get_parent_family_handle_list())


def get_relation_to_me(db, me_ancestors, person, gender=2):
    """Returns relationship label between ME and person, e.g. 'grandmother'."""
    other_ancestors = ancestors_with_distances(db, person)
    common = get_common_ancestors(db, me_ancestors, person)
    if not common:
        return None
    lca = common[0]
    u = me_ancestors[lca]
    d = other_ancestors[lca]
    label = relationship_label(u, d, gender)
    if u == 1 and d == 1:
        me_gid = next(g for g, dist in me_ancestors.items() if dist == 0)
        if is_half_sibling(db.get_person_from_gramps_id(me_gid), person):
            label = 'half-' + label
    return label


def _is_marriage(family):
    """True for Married and Civil Union families; other types are partnerships."""
    return int(family.get_relationship()) in (0, 2)


def _partner_label(family, gender=2):
    return {FEMALE: 'wife', MALE: 'husband'}.get(gender, 'spouse') if _is_marriage(family) else 'partner'


def _partners(db, person):
    """Yields (family, partner) for every family the person is a parent in, whatever its type."""
    for fam_handle in person.get_family_handle_list():
        family = db.get_family_from_handle(fam_handle)
        for handle in [family.get_father_handle(), family.get_mother_handle()]:
            if handle and handle != person.get_handle():
                partner = db.get_person_from_handle(handle)
                if partner:
                    yield family, partner


def is_related_by_marriage(db, me_ancestors, person):
    """Returns 'marriage' or 'partnership' if person is the spouse or partner of a blood
    relative of mine (according to the family type), else None."""
    me_ancestor_set = set(me_ancestors)
    for family, spouse in _partners(db, person):
        spouse_ancestors = ancestors_with_distances(db, spouse)
        if me_ancestor_set & set(spouse_ancestors):
            return 'marriage' if _is_marriage(family) else 'partnership'
    return None


def get_by_marriage_relation(db, me_ancestors, person, gender=2):
    """Returns a relation label for a person related by marriage, e.g. 'uncle' or 'step-grandfather'."""
    me_ancestor_set = set(me_ancestors)
    for family, spouse in _partners(db, person):
        spouse_ancestors = ancestors_with_distances(db, spouse)
        common = me_ancestor_set & set(spouse_ancestors)
        if not common:
            continue
        lca = min(common, key=lambda gid: me_ancestors[gid] + spouse_ancestors[gid])
        u = me_ancestors[lca]
        d = spouse_ancestors[lca]
        if u == 0 and d == 0:
            return _partner_label(family, gender)
        if u == 1 and d == 1:
            return None  # sibling's spouse — skip
        if not _is_marriage(family):
            # An unmarried partner is described through the relative, e.g. "1st cousin's partner"
            return f"{relationship_label(u, d, spouse.get_gender())}'s partner"
        label = relationship_label(u, d, gender)
        if d == 0:
            other_spouses = [
                db.get_person_from_handle(sh)
                for fh in spouse.get_family_handle_list()
                for fam in [db.get_family_from_handle(fh)]
                for sh in [fam.get_father_handle(), fam.get_mother_handle()]
                if sh and sh != spouse.get_handle() and sh != person.get_handle()
            ]
            if any(s and probably_alive(s, db) for s in other_spouses):
                return None
            label = 'step-' + label
        return label
    return None


def _ancestor_links(db, person):
    """Returns {gramps_id: (distance, child_gramps_id)} for all ancestors including self.

    child_gramps_id is the person through whom the ancestor was first reached, so a
    path back down to the person can be traced; it is None for the person themself.
    """
    result = {}
    queue = [(person, 0, None)]
    while queue:
        p, dist, via = queue.pop(0)
        gid = p.get_gramps_id()
        if gid in result:
            continue
        result[gid] = (dist, via)
        father, mother = get_parents(db, p)
        for parent in (father, mother):
            if parent:
                queue.append((parent, dist + 1, gid))
    return result


def _trace(links, target):
    """Path of gramps IDs from the person the links were built for up to target."""
    seq = []
    gid = target
    while gid is not None:
        seq.append(gid)
        gid = links[gid][1]
    return list(reversed(seq))


def _path_step(db, gid, link, direction, relation):
    person = db.get_person_from_gramps_id(gid)
    return {'person': person_data(db, person), 'link': link, 'direction': direction,
            'relation': relation, 'with': [], 'also_via': [], 'is_common_ancestor': False}


def _blood_path(db, me_links, person):
    """Steps from ME up to the closest common ancestor and down to person, or None if unrelated."""
    other_links = _ancestor_links(db, person)
    common = set(me_links) & set(other_links)
    if not common:
        return None
    best = min(me_links[g][0] + other_links[g][0] for g in common)
    lcas = [g for g in common if me_links[g][0] + other_links[g][0] == best]
    # Prefer the father when a couple are both closest common ancestors
    lcas.sort(key=lambda g: (db.get_person_from_gramps_id(g).get_gender() != MALE, g))
    lca = lcas[0]
    up = _trace(me_links, lca)
    down = _trace(other_links, lca)
    path = up + list(reversed(down))[1:]
    u = me_links[lca][0]

    steps = []
    for i, gid in enumerate(path):
        gender = db.get_person_from_gramps_id(gid).get_gender()
        if i == 0:
            link, direction, relation = None, None, None
        elif i <= u:
            link = {FEMALE: 'mother', MALE: 'father'}.get(gender, 'parent')
            direction = 'up'
            relation = relationship_label(i, 0, gender)
        else:
            link = {FEMALE: 'daughter', MALE: 'son'}.get(gender, 'child')
            direction = 'down'
            relation = relationship_label(u, i - u, gender)
            if u == 1 and i == 2 and is_half_sibling(db.get_person_from_gramps_id(path[0]), db.get_person_from_gramps_id(gid)):
                relation = 'half-' + relation
        steps.append(_path_step(db, gid, link, direction, relation))
    # Group the ancestor with their own spouse or partner; any other equally close
    # common ancestors belong to a different route (e.g. brothers who married sisters)
    lca_person = db.get_person_from_gramps_id(lca)
    partner_ids = {p.get_gramps_id() for _f, p in _partners(db, lca_person)}
    for other in lcas[1:]:
        target = steps[u]['with'] if other in partner_ids else steps[u]['also_via']
        target.append(person_data(db, db.get_person_from_gramps_id(other)))
    if steps[u]['with'] and u > 0:
        steps[u]['link'] = 'parents'
        steps[u]['relation'] = relationship_label(u, 0) + 's'  # e.g. grandparents
    if 0 < u < len(path) - 1:  # a turning point, not ME or the person themself
        steps[u]['is_common_ancestor'] = True
    return steps


def relationship_path(db, me, person):
    """Chain of people linking ME to person: a list of steps, or None if unrelated.

    Each step has 'person' (person_data), 'link' (how they relate to the previous
    step: father, mother, son, daughter, husband, wife, partner), 'direction' (up,
    down or marriage), 'relation' (their relation to ME), 'with' (the ancestor's
    spouse when both are closest common ancestors) and 'also_via' (equally close
    common ancestors on a different route, e.g. brothers who married sisters).
    """
    me_links = _ancestor_links(db, me)
    steps = _blood_path(db, me_links, person)
    if steps is not None:
        return steps
    for family, spouse in _partners(db, person):
        spouse_steps = _blood_path(db, me_links, spouse)
        if spouse_steps is not None:
            link = _partner_label(family, person.get_gender())
            return spouse_steps + [_path_step(db, person.get_gramps_id(), link, 'marriage', None)]
    return None


def get_children(db, person):
    children = []
    for fam_handle in person.get_family_handle_list():
        family = db.get_family_from_handle(fam_handle)
        for child_ref in family.get_child_ref_list():
            child = db.get_person_from_handle(child_ref.get_reference_handle())
            if child:
                children.append(child)
    return children


def collect_all_people(db):
    return {
        p.get_gramps_id(): person_data(db, p)
        for p in db.iter_people()
    }


def collect_ancestors(db, person, generation=0, ancestors=None, couple_slot=None, _slot_counter=None):
    if ancestors is None:
        ancestors = {}
        _slot_counter = [0]
    gid = person.get_gramps_id()
    if gid in ancestors:
        return ancestors
    data = person_data(db, person)
    data['generation'] = generation
    data['couple_slot'] = couple_slot
    ancestors[gid] = data
    father, mother = get_parents(db, person)
    if father or mother:
        slot = _slot_counter[0]
        _slot_counter[0] += 1
        if father:
            collect_ancestors(db, father, generation + 1, ancestors, slot, _slot_counter)
        if mother:
            collect_ancestors(db, mother, generation + 1, ancestors, slot, _slot_counter)
    return ancestors


def collect_ancestor_tree(db, person, max_gen=4):
    """Return (nodes, grid_rows, grid_cols) for a pedigree chart.

    Each node is person_data plus 'gen' and 'grid_style' (CSS grid placement).
    Ahnentafel numbering: subject=1, father=2, mother=3, paternal GF=4, etc.
    """
    leaves = 1 << max_gen
    nodes = []
    queue = [(person, 1)]
    while queue:
        p, ahn = queue.pop(0)
        gen = ahn.bit_length() - 1
        if gen > max_gen:
            continue
        pos = ahn - (1 << gen)
        span = leaves >> gen
        row_start = pos * span + 1
        row_end = row_start + span
        data = person_data(db, p)
        data['gen'] = gen
        data['grid_style'] = f'grid-column:{gen + 1};grid-row:{row_start}/{row_end}'
        father, mother = get_parents(db, p)
        data['has_parents'] = bool(father or mother)
        data['has_further'] = gen == max_gen and data['has_parents']
        nodes.append(data)
        if father:
            queue.append((father, ahn * 2))
        if mother:
            queue.append((mother, ahn * 2 + 1))
    return nodes, leaves, max_gen + 1


def collect_all_descendants(db, person):
    """Returns {gramps_id: person_data} for all descendants, each with a 'generation' key."""
    result = {}
    seen = {person.get_gramps_id()}
    queue = [(child, 1) for child in get_children(db, person)]
    while queue:
        p, gen = queue.pop(0)
        gid = p.get_gramps_id()
        if gid in seen:
            continue
        seen.add(gid)
        data = person_data(db, p)
        data['generation'] = gen
        result[gid] = data
        queue.extend((child, gen + 1) for child in get_children(db, p))
    return result


def group_descendants_by_generation(descendants):
    by_gen = {}
    for data in descendants.values():
        by_gen.setdefault(data['generation'], []).append(data)
    return [
        {'gen': g, 'people': sorted(people, key=lambda p: p['birth_year'] or 9999)}
        for g, people in sorted(by_gen.items())
    ]


def count_descendants(db, person):
    count = 0
    seen = set()
    queue = [person]
    while queue:
        p = queue.pop(0)
        gid = p.get_gramps_id()
        if gid in seen:
            continue
        seen.add(gid)
        children = get_children(db, p)
        count += len(children)
        queue.extend(children)
    return count


def collect_descendant_tree(db, person, max_gen=4):
    """Return (nodes, grid_rows, grid_cols) for a descendants chart.

    Grid: row = generation (1-indexed), column = leaf position (1-indexed).
    """
    def count_leaves(p, gen):
        if gen >= max_gen:
            return 1
        children = get_children(db, p)
        if not children:
            return 1
        return sum(count_leaves(c, gen + 1) for c in children)

    nodes = []

    def place_nodes(p, gen, col_start):
        data = person_data(db, p)
        all_children = get_children(db, p)
        visible_children = all_children if gen < max_gen else []
        leaf_count = count_leaves(p, gen)
        data['gen'] = gen
        data['grid_style'] = f'grid-row:{gen + 1};grid-column:{col_start + 1}/{col_start + leaf_count + 1}'
        data['num_children'] = len(all_children)
        data['has_children'] = bool(all_children)
        data['has_further'] = gen == max_gen and bool(all_children)
        nodes.append(data)
        cursor = col_start
        for child in visible_children:
            place_nodes(child, gen + 1, cursor)
            cursor += count_leaves(child, gen + 1)

    place_nodes(person, 0, 0)
    total_leaves = count_leaves(person, 0)
    return nodes, max_gen + 1, total_leaves


def place_coords(place):
    """(lat, lon) as floats, or (None, None) if the place has no coordinates Gramps can read.

    Gramps lets any text be entered as a coordinate. conv_lat_lon accepts the formats Gramps
    itself understands (decimal, degrees/minutes/seconds, N/S/E/W suffixes) and returns None
    for anything else, so unreadable coordinates are ignored rather than breaking the build.
    """
    lat, lon = conv_lat_lon(place.get_latitude() or '', place.get_longitude() or '', 'D.D8')
    if lat is None or lon is None:
        return None, None
    return float(lat), float(lon)


def place_data(place):
    lat, lon = place_coords(place)
    if lat is None:
        label = f"{place.get_gramps_id()} ({place.get_name().get_value()})"
        if place.get_latitude() or place.get_longitude():
            print(f"  WARNING: ignoring unreadable coordinates for place {label}: "
                  f"{place.get_latitude()!r}, {place.get_longitude()!r}. "
                  f"Enter decimal latitude and longitude in Gramps to show it on maps")
        else:
            print(f"  WARNING: place {label} has no coordinates, so it will not appear on maps")
    return {
        'gramps_id': place.get_gramps_id(),
        'name': place.get_name().get_value(),
        'type': str(place.get_type()),
        'lat': lat,
        'lon': lon,
        'parent_handles': [ref.get_reference_handle() for ref in place.get_placeref_list()],
    }


def _event_parties(db, include_children=False):
    """event handle -> {'people': [person dicts], 'couple': (father, mother) | None[, 'children']}.

    Each person dict carries a 'role': None for the person's own event, otherwise the role
    name (e.g. 'Informant'). Primary participants are listed first.
    """
    event_parties = {}
    for person in db.iter_people():
        pdata = person_data(db, person)
        for eref in person.get_event_ref_list():
            h = eref.get_reference_handle()
            entry = event_parties.setdefault(h, {'people': [], 'couple': None})
            entry['people'].append({**pdata, 'role': event_role(eref)})
    for family in db.iter_families():
        fh = family.get_father_handle()
        mh = family.get_mother_handle()
        father = person_data(db, db.get_person_from_handle(fh)) if fh else None
        mother = person_data(db, db.get_person_from_handle(mh)) if mh else None
        children = None
        if include_children:
            children = sorted(
                [person_data(db, db.get_person_from_handle(cr.get_reference_handle()))
                 for cr in family.get_child_ref_list()],
                key=lambda p: p['birth_year'] or 9999,
            )
        for eref in family.get_event_ref_list():
            h = eref.get_reference_handle()
            entry = event_parties.setdefault(h, {'people': [], 'couple': None})
            entry['couple'] = (father, mother)
            if include_children:
                entry['children'] = children
    for entry in event_parties.values():
        entry['people'].sort(key=lambda p: p['role'] is not None)
    return event_parties


def _primary_people(parties):
    """Everyone whose own event this is: primary-role participants plus the couple."""
    people = [p for p in parties['people'] if not p['role']]
    if parties['couple']:
        people += [p for p in parties['couple'] if p]
    return people


def build_place_event_index(db):
    """Returns (place_handle -> [event_dict], event_handle -> [person_data]) indexes."""
    from greatgramps.gramps_data import format_date, EVENT_TYPE_LABELS

    event_parties = _event_parties(db)

    place_index = {}
    for event in db.iter_events():
        ph = event.get_place_handle()
        if not ph:
            continue
        etype = int(event.get_type())
        parties = event_parties.get(event.get_handle(), {'people': [], 'couple': None})
        gid = event.get_gramps_id()
        all_people = _primary_people(parties)
        has_photo = any(
            db.get_media_from_handle(ref.get_reference_handle()).get_mime_type().startswith('image/')
            for ref in event.get_media_list()
        )
        grave_url = None
        if etype == int(EventType.BURIAL):
            grave_url = next((p['grave_url'] for p in all_people if p.get('grave_url')), None)
        tag_names = {db.get_tag_from_handle(h).get_name() for h in event.get_tag_list()}
        entry = {
            'type': EVENT_TYPE_LABELS.get(etype, str(event.get_type())),
            'date': format_date(event.get_date_object()),
            'year': event.get_date_object().get_year() or None,
            'people': parties['people'],
            'couple': parties['couple'],
            'gramps_id': gid,
            'url_slug': event_url_slug(gid),
            'has_photo': has_photo,
            'grave_url': grave_url,
            'is_interesting': 'Interesting' in tag_names,
            'is_conflict': 'Conflict' in tag_names,
        }
        place_index.setdefault(ph, []).append(entry)

    for events in place_index.values():
        events.sort(key=lambda e: e['year'] or 9999)

    return place_index


def build_event_list(db, ancestor_ids):
    """Returns all events with an is_ancestor_event flag, sorted by year."""
    event_parties = _event_parties(db)

    events = []
    for event in db.iter_events():
        parties = event_parties.get(event.get_handle(), {'people': [], 'couple': None})
        people = parties['people']
        couple = parties['couple']
        all_people = _primary_people(parties)
        year = event.get_date_object().get_year() or None
        is_ancestor_event = any(p['gramps_id'] in ancestor_ids for p in all_people)
        etype = int(event.get_type())
        place_h = event.get_place_handle()
        place_obj = db.get_place_from_handle(place_h) if place_h else None
        gid = event.get_gramps_id()
        has_photo = any(
            db.get_media_from_handle(ref.get_reference_handle()).get_mime_type().startswith('image/')
            for ref in event.get_media_list()
        )
        lat, lon = place_coords(place_obj) if place_obj else (None, None)
        grave_url = None
        if etype == int(EventType.BURIAL):
            grave_url = next((p['grave_url'] for p in all_people if p.get('grave_url')), None)
        tag_names = sorted(db.get_tag_from_handle(h).get_name() for h in event.get_tag_list())
        events.append({
            'gramps_id': gid,
            'url_slug': event_url_slug(gid),
            'type': EVENT_TYPE_LABELS.get(etype, str(event.get_type())),
            'date': format_date(event.get_date_object()),
            'year': year,
            'ymd': event.get_date_object().get_ymd(),
            'people': people,
            'couple': couple,
            'place': place_obj.get_name().get_value() if place_obj else None,
            'place_id': place_obj.get_gramps_id() if place_obj else None,
            'lat': lat,
            'lon': lon,
            'is_ancestor_event': is_ancestor_event,
            'has_photo': has_photo,
            'grave_url': grave_url,
            'tags': tag_names,
            'is_interesting': 'Interesting' in tag_names,
            'is_conflict': 'Conflict' in tag_names,
        })

    events.sort(key=lambda e: e['year'] or 9999)
    return events


def build_event_pages_data(db, db_path):
    """Returns {gramps_id: event_detail} for all events, with deduplicated participants."""
    event_parties = _event_parties(db, include_children=True)

    result = {}
    for event in db.iter_events():
        handle = event.get_handle()
        parties = event_parties.get(handle, {'people': [], 'couple': None, 'children': []})
        etype = int(event.get_type())
        place_h = event.get_place_handle()
        place_obj = db.get_place_from_handle(place_h) if place_h else None
        notes = []
        for note_handle in event.get_note_list():
            note = db.get_note_from_handle(note_handle)
            text = str(note.get()).strip()
            if text:
                notes.append(text)
        seen = set()
        participants = []
        couple = parties['couple']
        if couple:
            for p in couple:
                if p and p['gramps_id'] not in seen:
                    seen.add(p['gramps_id'])
                    participants.append(p)
        for p in parties['people']:
            if p['gramps_id'] not in seen:
                seen.add(p['gramps_id'])
                participants.append(p)
        if not couple:
            participants.sort(key=lambda p: (p['role'] is not None, p['birth_year'] or 9999))
        gid = event.get_gramps_id()
        tag_names = {db.get_tag_from_handle(h).get_name() for h in event.get_tag_list()}
        result[event_url_slug(gid)] = {
            'gramps_id': gid,
            'url_slug': event_url_slug(gid),
            'type': EVENT_TYPE_LABELS.get(etype, str(event.get_type())),
            'date': format_date(event.get_date_object()),
            'year': event.get_date_object().get_year() or None,
            'ymd': event.get_date_object().get_ymd(),
            'place': place_obj.get_name().get_value() if place_obj else None,
            'place_id': place_obj.get_gramps_id() if place_obj else None,
            'description': event.get_description() or None,
            'notes': notes,
            'people': participants,
            'couple': couple,
            'children': parties.get('children', []),
            'photos': get_event_photos(db, event, db_path),
            'is_interesting': 'Interesting' in tag_names,
            'is_conflict': 'Conflict' in tag_names,
        }
    return result


def build_birthday_list(db):
    """Returns birthdays grouped by month, each month having a list of days with people."""
    by_date = {}
    for person in db.iter_people():
        birth = get_event(db, person, EventType.BIRTH)
        if not birth:
            continue
        date_obj = birth.get_date_object()
        month = date_obj.get_month()
        day = date_obj.get_day()
        if not month or not day:
            continue
        pdata = person_data(db, person)
        by_date.setdefault((month, day), []).append(pdata)

    for people in by_date.values():
        people.sort(key=lambda p: p['birth_year'] or 9999)

    by_month = {}
    for (month, day), people in sorted(by_date.items()):
        by_month.setdefault(month, []).append({'day': day, 'people': people})

    return [
        {'month': month, 'month_name': MONTH_NAMES[month], 'days': days}
        for month, days in sorted(by_month.items())
    ]


def _collect_photos(db, obj, db_path):
    photos = []
    for ref in obj.get_media_list():
        media = db.get_media_from_handle(ref.get_reference_handle())
        mime = media.get_mime_type()
        if not mime:
            raise ValueError(f"Media has no MIME type: {media.get_gramps_id()} ({media.get_path()})")
        if not mime.startswith('image/'):
            continue
        src = _resolve_media_path(db, media.get_path(), db_path)
        if not src.is_file():
            print(f"  WARNING: media file not found, skipping: {src} ({media.get_gramps_id()})")
            continue
        photos.append({
            'media_id': media.get_gramps_id(),
            'src': src,
            'rect': ref.get_rectangle(),
            'description': media.get_description(),
        })
    return photos


def get_person_notes(db, person) -> list[str]:
    notes = []
    for handle in person.get_note_list():
        note = db.get_note_from_handle(handle)
        text = str(note.get()).strip()
        if text:
            notes.append(text)
    return notes


def get_person_attributes(person) -> list[dict]:
    return [
        {'type': str(attr.get_type()), 'value': attr.get_value()}
        for attr in person.get_attribute_list()
    ]


def get_occupations(person) -> list[dict]:
    occupations = []
    for attr in person.get_attribute_list():
        if attr.get_type() == AttributeType(AttributeType.OCCUPATION):
            value = attr.get_value()
            m = re.search(r'\((\d{4})\)\s*$', value)
            year = int(m.group(1)) if m else None
            label = value[:m.start()].strip() if m else value
            occupations.append({'label': label, 'year': year})
    return sorted(occupations, key=lambda o: o['year'] or 0)


def get_photos(db, person, db_path):
    return _collect_photos(db, person, db_path)


def get_event_photos(db, event, db_path):
    return _collect_photos(db, event, db_path)


def get_all_person_pictures(db, person, db_path):
    """Return all photos attached to a person or their events, with source metadata."""
    pictures = []
    seen_media_ids = set()

    def _add(photos, page_url, page_label, year=None):
        for p in photos:
            if p['media_id'] in seen_media_ids:
                continue
            seen_media_ids.add(p['media_id'])
            pictures.append({**p, 'page_url': page_url, 'page_label': page_label, 'year': year})

    _add(_collect_photos(db, person, db_path), f'/people/{person.get_gramps_id()}/', 'Profile', year=None)

    for eref in person.get_event_ref_list():
        event = db.get_event_from_handle(eref.get_reference_handle())
        etype = int(event.get_type())
        label = EVENT_TYPE_LABELS.get(etype, str(event.get_type()))
        role = event_role(eref)
        if role:
            label = f'{label} ({role.lower()})'
        year = event.get_date_object().get_year() or None
        slug = event_url_slug(event.get_gramps_id())
        _add(_collect_photos(db, event, db_path), f'/events/{slug}/', label, year=year)

    for fam_handle in person.get_family_handle_list():
        family = db.get_family_from_handle(fam_handle)
        for eref in family.get_event_ref_list():
            event = db.get_event_from_handle(eref.get_reference_handle())
            etype = int(event.get_type())
            label = EVENT_TYPE_LABELS.get(etype, str(event.get_type()))
            year = event.get_date_object().get_year() or None
            slug = event_url_slug(event.get_gramps_id())
            _add(_collect_photos(db, event, db_path), f'/events/{slug}/', label, year=year)

    pictures.sort(key=lambda p: p['year'] or 9999)
    return pictures


CENSUS_DATES = {
    1841: (6,  6, 1841),
    1851: (30, 3, 1851),
    1861: (7,  4, 1861),
    1871: (2,  4, 1871),
    1881: (3,  4, 1881),
    1891: (5,  4, 1891),
    1901: (31, 3, 1901),
    1911: (2,  4, 1911),
    1921: (19, 6, 1921),
    1939: (29, 9, 1939),
}


def _household_name(description, year):
    if not description:
        return None
    s = description
    for prefix in (f'{year} census - ', f'{year} register - '):
        if s.lower().startswith(prefix.lower()):
            s = s[len(prefix):]
            break
    if s.lower().endswith(' household'):
        s = s[:-len(' household')]
    return s.strip() or description


def _name_tokens(name):
    return [t for t in (name or '').lower().replace(',', ' ').split() if t]


def census_head_of_household(household_name, people):
    """Best guess at the head of household for a census event.

    Tries to match the household name against the people on the record: an exact name
    match first, then first name + surname (across primary and alternate/married names),
    then first name alone. Falls back to the oldest person. People are expected to be
    sorted oldest first, so the first match in each tier is the oldest candidate.
    """
    if not people:
        return None
    tokens = _name_tokens(household_name)
    if not tokens:
        return people[0]
    target = ' '.join(tokens)
    first, last = tokens[0], tokens[-1]

    def names_of(p):
        yield p['given'], p['surname'], p['full_name']
        for alt in p.get('alt_names', []):
            yield alt['given'], alt['surname'], alt['full_name']

    for p in people:
        if any(' '.join(_name_tokens(full)) == target for _, _, full in names_of(p)):
            return p
    for p in people:
        for given, surname, _ in names_of(p):
            g = _name_tokens(given)
            if g and g[0] == first and (surname or '').lower() == last:
                return p
    for p in people:
        g = _name_tokens(p['given'])
        if g and g[0] == first:
            return p
    return people[0]


def census_family_tree(db, people):
    """Build a miniature family tree from only the people on a census record.

    Returns a list of tree nodes, each {'person', 'partner', 'married', 'groups': [{'label', 'children': [nodes]}]}.
    Only Gramps families with at least two members on the record are used, so people with no
    relatives on the record are left out. Where a couple both appear, the one whose subtree covers
    more of the record is used as the node and the other is shown as their partner, so that a
    person with children from more than one relationship keeps all of them under one box.
    """
    people_by_id = {p['gramps_id']: p for p in people}
    ids = set(people_by_id)
    families = {}
    for gid in ids:
        person = db.get_person_from_gramps_id(gid)
        if not person:
            continue
        for fh in list(person.get_family_handle_list()) + list(person.get_parent_family_handle_list()):
            if fh in families:
                continue
            family = db.get_family_from_handle(fh)
            if not family:
                continue
            def gid_of(handle):
                if not handle:
                    return None
                p = db.get_person_from_handle(handle)
                g = p.get_gramps_id() if p else None
                return g if g in ids else None
            father = gid_of(family.get_father_handle())
            mother = gid_of(family.get_mother_handle())
            children = [g for g in (gid_of(ref.ref) for ref in family.get_child_ref_list()) if g]
            members = [g for g in (father, mother) if g] + children
            if len(members) < 2:
                continue
            families[fh] = {
                'father': father,
                'mother': mother,
                'children': children,
                'married': int(family.get_relationship()) in (0, 2),
            }

    families_of = {}
    has_parent = set()
    for fam in families.values():
        for parent in (fam['father'], fam['mother']):
            if parent:
                families_of.setdefault(parent, []).append(fam)
        has_parent.update(fam['children'])

    def partner_of(fam, gid):
        return fam['mother'] if fam['father'] == gid else fam['father']

    def reach(gid, seen):
        seen = seen | {gid}
        total = 1
        for fam in families_of.get(gid, []):
            partner = partner_of(fam, gid)
            if partner and partner not in seen:
                total += 1
            for child in fam['children']:
                if child not in seen:
                    total += reach(child, seen)
        return total

    visited = set()

    def node(gid):
        visited.add(gid)
        person = people_by_id[gid]
        fams = families_of.get(gid, [])
        # the first partner on the record is shown beside the person; any others are rare and
        # appear only as a label on their children
        couple = next((f for f in fams if partner_of(f, gid)), None)
        partner = partner_of(couple, gid) if couple else None
        if partner:
            visited.add(partner)
        groups = []
        for fam in fams:
            fam_partner = partner_of(fam, gid)
            kids = sorted(
                (c for c in fam['children'] if c not in visited),
                key=lambda c: people_by_id[c]['birth_year'] or 9999,
            )
            if not kids:
                continue
            if fam_partner == partner or not partner:
                label = None
            elif fam_partner:
                label = f"children with {people_by_id[fam_partner]['full_name']}"
            else:
                label = f"{person['given'].split()[0] if person['given'] else person['full_name']}'s children"
            groups.append({'label': label, 'children': [node(c) for c in kids]})
        return {
            'person': person,
            'partner': people_by_id.get(partner),
            'married': couple['married'] if couple else False,
            'groups': groups,
        }

    roots = [gid for gid in families_of if gid not in has_parent]
    roots.sort(key=lambda g: (
        -reach(g, set()),
        0 if people_by_id[g]['gender'] == 1 else 1,
        people_by_id[g]['birth_year'] or 9999,
    ))
    trees = []
    for gid in roots:
        if gid not in visited:
            trees.append(node(gid))
    # anyone left is a child whose parent is not on the record but who has children of their own here
    for gid in sorted(families_of, key=lambda g: people_by_id[g]['birth_year'] or 9999):
        if gid not in visited:
            trees.append(node(gid))
    return trees


def build_census_data(db):
    """Returns {year: [event_dicts]} for all Census events, sorted by description within each year."""
    event_people = {}
    for person in db.iter_people():
        pdata = person_data(db, person)
        for eref in person.get_event_ref_list():
            h = eref.get_reference_handle()
            event_people.setdefault(h, []).append(pdata)

    by_year = {}
    for event in db.iter_events():
        if int(event.get_type()) != EventType.CENSUS:
            continue
        year = event.get_date_object().get_year() or None
        if not year:
            continue
        place_h = event.get_place_handle()
        place_obj = db.get_place_from_handle(place_h) if place_h else None
        notes = []
        for note_handle in event.get_note_list():
            note = db.get_note_from_handle(note_handle)
            text = str(note.get()).strip()
            if text:
                notes.append(text)
        people = sorted(
            event_people.get(event.get_handle(), []),
            key=lambda p: p['birth_year'] or 9999,
        )
        gid = event.get_gramps_id()
        description = event.get_description() or None
        has_photo = any(
            db.get_media_from_handle(ref.get_reference_handle()).get_mime_type().startswith('image/')
            for ref in event.get_media_list()
        )
        by_year.setdefault(year, []).append({
            'gramps_id': gid,
            'url_slug': event_url_slug(gid),
            'description': description,
            'household_name': _household_name(description, year),
            'date': format_date(event.get_date_object()),
            'year': year,
            'place': place_obj.get_name().get_value() if place_obj else None,
            'place_id': place_obj.get_gramps_id() if place_obj else None,
            'notes': notes,
            'people': people,
            'has_photo': has_photo,
        })

    for events in by_year.values():
        events.sort(key=lambda e: e['description'] or '')

    return by_year
