"""Gemini-only additions to the existing bilingual outlet registry."""
from functools import lru_cache
import re

from news_outlet_registry import (_aliases, _preferred_fa_names, _text_lines,
                                  _score, normalize)

# English display labels for Persian-only brands are transliterations, not
# invented English editions. Keep aliases narrow to avoid attributing subjects.
EXTRA = (
    ('Iranian Labour News Agency (ILNA)', 'ایلنا', 'خبرگزاری کار ایران;ILNA'),
    ('IRIB News', 'خبرگزاری صداوسیما', 'صدا و سیما;صداوسیما;اخبار صداوسیما'),
    ('Young Journalists Club (YJC)', 'باشگاه خبرنگاران جوان', 'YJC'),
    ('Mizan News Agency', 'خبرگزاری میزان', 'میزان نیوز;Mizan Online'),
    ('Borna News', 'خبرگزاری برنا', 'برنا نیوز;Borna'),
    ('Student News Network (SNN)', 'خبرگزاری دانشجو', 'SNN'),
    ('International Quran News Agency (IQNA)', 'ایکنا', 'خبرگزاری ایکنا;IQNA'),
    ('Shabestan News Agency', 'خبرگزاری شبستان', ''),
    ('Defa Press', 'دفاع‌پرس', 'دفاع پرس;خبرگزاری دفاع مقدس'),
    ('ICANA', 'خانه ملت', 'خبرگزاری خانه ملت'),
    ('Khabar Online', 'خبرآنلاین', 'خبر آنلاین;Khabaronline'),
    ('Tabnak', 'تابناک', ''),
    ('Asr Iran', 'عصر ایران', 'Asriran'),
    ('Entekhab', 'انتخاب', 'پایگاه خبری انتخاب;سایت انتخاب'),
    ('Fararu', 'فرارو', ''),
    ('Hamshahri Online', 'همشهری آنلاین', 'روزنامه همشهری;همشهری'),
    ('Nour News', 'نورنیوز', 'نور نیوز;Nournews'),
    ('Donya-e Eqtesad', 'دنیای اقتصاد', 'Donya-e-Eqtesad'),
    ('Eghtesad News', 'اقتصادنیوز', 'اقتصاد نیوز'),
    ('Eghtesad Online', 'اقتصاد آنلاین', 'اقتصادآنلاین'),
    ('Financial Tribune', 'فایننشال تریبون', 'فایننشیال تریبون'),
    ('Etemad', 'اعتماد', 'روزنامه اعتماد;اعتماد آنلاین;اعتمادآنلاین'),
    ('Shargh', 'شرق', 'روزنامه شرق;شرق دیلی'),
    ('Kayhan', 'کیهان', 'روزنامه کیهان'),
    ('Iran Newspaper', 'روزنامه ایران', ''),
    ('Jam-e Jam', 'جام جم', 'روزنامه جام جم;جام‌جم'),
    ('Khorasan Newspaper', 'روزنامه خراسان', ''),
    ('Shana', 'شانا', 'شبکه اطلاع‌رسانی نفت و انرژی'),
    ('Iran International', 'ایران اینترنشنال', 'ایران‌اینترنشنال'),
    ('BBC Persian', 'بی‌بی‌سی فارسی', 'بی بی سی فارسی;BBC Farsi'),
    ('Radio Farda', 'رادیو فردا', ''),
    ('VOA Persian', 'صدای آمریکا (فارسی)', 'صدای آمریکا فارسی;VOA Farsi'),
    ('Manoto', 'منوتو', 'من و تو;من‌وتو'),
    ('IranWire', 'ایران‌وایر', 'ایران وایر;Iran Wire'),
    ('HRANA', 'هرانا', 'خبرگزاری هرانا'),
    ('Hengaw', 'هه‌نگاو', 'هنگاو;هه نگاو'),
    ('Zman Yisrael', 'زمان اسرائیل', 'زمان یسرائیل'),
    ('0404 News', 'خبرگزاری ۰۴۰۴', '0404;۰۴۰۴'),
    ('Hamal', 'حمال', 'خبرگزاری حمال;חמ״ל'),
    ('DR News', 'دی‌آر دانمارک', 'DR Nyheder;رادیو تلویزیون دانمارک'),
    ('TV 2 Denmark', 'تی‌وی ۲ دانمارک', 'TV 2 Danmark;شبکه ۲ دانمارک'),
    ('NRK', 'ان‌آرکی نروژ', 'ان آر کی;NRK Nyheter'),
    ('SVT Nyheter', 'اس‌وی‌تی سوئد', 'SVT;اس وی تی'),
    ('Yle', 'یله فنلاند', 'Yle News;اولیس‌رادیو'),
    ('ORF', 'او‌آر‌اف اتریش', 'ORF News;او آر اف'),
    ('SRF', 'اس‌آر‌اف سوئیس', 'SRF News;اس آر اف'),
    ('RTÉ News', 'آر‌تی‌ای ایرلند', 'RTE News;RTÉ'),
    ('RTP Notícias', 'آر‌تی‌پی پرتغال', 'RTP Noticias'),
    ('Swissinfo', 'سوئیس‌اینفو', 'سوئیس اینفو;SWI swissinfo.ch'),
    ('The Irish Times', 'آیریش تایمز', 'ایریش تایمز'),
    ('Dagens Nyheter', 'داگنس نیهتر', ''),
    ('Aftonbladet', 'آفتون‌بلادت', 'آفتون بلادت'),
    ('Helsingin Sanomat', 'هلسینکین سانومات', ''),
    ('Berlingske', 'برلینسکه', 'برلینگسکه'),
    ('Jyllands-Posten', 'یولاندز پوستن', 'یولندز پستن'),
    ('Politiken', 'پولیتیکن', ''),
    ('The Hollywood Reporter', 'هالیوود ریپورتر', 'THR;هالیوود رپورتر'),
    ('Variety', 'ورایتی', 'مجله ورایتی'),
    ('Deadline Hollywood', 'ددلاین هالیوود', 'ددلاین'),
    ('Entertainment Weekly', 'انترتینمنت ویکلی', ''),
    ('ESPN', 'ای‌اس‌پی‌ان', 'ای اس پی ان;شبکه ESPN'),
    ('The Athletic', 'اتلتیک', 'دی اتلتیک'),
    ('Sky Sports', 'اسکای اسپورتس', 'اسکای اسپورت'),
    ('L’Équipe', 'اکیپ', "L'Equipe;روزنامه اکیپ"),
    ('Marca', 'مارکا', 'روزنامه مارکا'),
    ('AS', 'آس', 'روزنامه آس;Diario AS'),
    ('Mundo Deportivo', 'موندو دپورتیوو', ''),
    ('Kicker', 'کیکر', 'مجله کیکر'),
    ('Wired', 'وایرد', 'وایرِد;مجله وایرد'),
    ('The Verge', 'ورج', 'د ورج'),
    ('TechCrunch', 'تک‌کرانچ', 'تک کرانچ'),
    ('Ars Technica', 'آرس تکنیکا', ''),
    ('Defense News', 'دیفنس نیوز', 'دفنس نیوز'),
    ('Breaking Defense', 'بریکینگ دیفنس', 'بریکینگ دفنس'),
    ('The War Zone', 'وار زون', 'The War Zone;وارزون'),
    ('Military Times', 'میلیتاری تایمز', ''),
    ('Foreign Policy', 'فارین پالیسی', 'فارن پالیسی'),
    ('Foreign Affairs', 'فارین افرز', 'فارن افرز'),
    ('CalMatters', 'کل‌مترز', 'Cal Matters'),
    ('Honolulu Civil Beat', 'هونولولو سیویل بیت', ''),
    ('Montana Free Press', 'مونتانا فری پرس', ''),
    ('Mississippi Today', 'می‌سی‌سی‌پی تودی', ''),
    ('The Nevada Independent', 'نوادا ایندیپندنت', ''),
)

@lru_cache(maxsize=1)
def entries():
    labels = dict(_preferred_fa_names())
    aliases = {name: {normalize(name), normalize(fa)} for name, fa in labels.items()}
    for key, name in _aliases()[0]:
        aliases[name].add(key)
    for en, fa, other in EXTRA:
        labels[en] = fa
        aliases.setdefault(en, set()).update(normalize(x) for x in [en, fa, *other.split(';')] if x)
    # Common shorthand, including actual Israeli source heading. Avoid bare AS
    # as an English preposition: context scorer still requires attribution.
    aliases['N12'].update(normalize(x) for x in ['Channel 12', 'شبکه ۱۲ اسرائیل', 'شبکه 12 اسرائیل', 'کانال ۱۲ اسرائیل', 'کانال 12 اسرائیل'])
    aliases['Kan News'].add(normalize('کان'))
    aliases['Associated Press (AP)'].add(normalize('آسوشیتدپرس'))
    return {en: (fa, frozenset(a for a in aliases[en] if a)) for en, fa in labels.items()}

@lru_cache(maxsize=1)
def alias_index():
    index = {}
    for en, (_, aliases) in entries().items():
        for alias in aliases:
            index.setdefault(alias, set()).add(en)
    return index

def canonical(name):
    matches = alias_index().get(normalize(name), set())
    return next(iter(matches)) if len(matches) == 1 else None

def credit(en):
    return entries()[en][0] + ' | ' + en

@lru_cache(maxsize=1)
def _patterns():
    return [(re.compile(r'(?<!\w)' + re.escape(alias) + r'(?!\w)'), alias, names)
            for alias, names in alias_index().items()]

def _matches(text):
    for pattern, alias, names in _patterns():
        for match in pattern.finditer(text):
            for name in names:
                yield match, alias, name

def _lines(text):
    for line in _text_lines(text):
        # Already formatted incoming headers may have any category + emoji.
        line = re.sub(r'^#[\w]+\s*[|｜:：-]?\s*', '', line)
        yield line

def candidates(original, limit=16):
    """Only relevant names enter the ONE Gemini request; no extra API lookup."""
    scores = {}
    for idx, line in enumerate(_lines(original)):
        for match, alias, en in _matches(line):
            score, _ = _score(line, match.start(), match.end(), alias)
            # Ignore very short ambiguous names unless explicitly attributed.
            if not score and len(alias) < 4:
                continue
            rank = (score, len(alias), -idx)
            if rank > scores.get(en, (-1, 0, 0)):
                scores[en] = rank
    return [credit(en) for en in sorted(scores, key=lambda n: (scores[n], n), reverse=True)[:limit]]

def explicitly_attributed(original):
    # Do not treat a mere media mention or a repost signature as attribution.
    ranks = {}
    for idx, line in enumerate(_lines(original)):
        for match, alias, en in _matches(line):
            score, reporter = _score(line, match.start(), match.end(), alias)
            if score:
                value = (score, len(alias), -idx)
                if value > ranks.get(en, ((0,0,0), False))[0]:
                    ranks[en] = (value, reporter)
    if not ranks:
        return None
    ordered = sorted(ranks, key=lambda n: ranks[n][0], reverse=True)
    if len(ordered) > 1 and ranks[ordered[0]][0] == ranks[ordered[1]][0]:
        return None
    return ordered[0], ranks[ordered[0]][1]

def evidence_names(en, evidence):
    return en in {name for _, _, name in _matches(normalize(evidence))}
