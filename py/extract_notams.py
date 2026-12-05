# -*- coding: utf-8 -*-
"""패키지 PDF에서 전체 NOTAM을 번호·유효기간·구간·본문으로 추출 → JSON."""
import pymupdf, re, sys, json
sys.stdout.reconfigure(encoding='utf-8')

NID_RE   = re.compile(r'\b([A-Z]{4})\s+((?:[A-Z]{1,4}\d+|[A-Z]\d{4})/\d{2})\b')
VALID_RE = re.compile(r'(\d{2}[A-Z]{3}\d{2}\s+\d{2}:\d{2})\s*-\s*(UFN|\d{2}[A-Z]{3}\d{2}\s+\d{2}:\d{2})')
SECT_RE  = re.compile(r'\[(DEP|DEST|ALTN|ENRT|ERA|TOALTN)\]\s*([A-Z]{4})')
COORD_RE = re.compile(r'\d{2,3}\d{2}(?:\d{2})?[NS]\d{3}\d{2}(?:\d{2})?[EW]')

def extract(path):
    doc = pymupdf.open(path)
    notams = {}
    cur_section = None
    order = 0
    for pno in range(doc.page_count):
        blocks = sorted(doc[pno].get_text('blocks'), key=lambda b: (b[1], b[0]))
        for b in blocks:
            text = b[4]
            sm = SECT_RE.search(text)
            if sm:
                cur_section = f'{sm.group(1)}:{sm.group(2)}'
            for m in NID_RE.finditer(text):
                nid = f'{m.group(1)} {m.group(2)}'
                vm = VALID_RE.search(text)
                score = len(text) + (2000 if 'E)' in text else 0) + (1500 if vm else 0)
                if nid not in notams or score > notams[nid]['_score']:
                    if nid not in notams: order += 1
                    notams[nid] = dict(
                        nid=nid, airport=m.group(1), section=cur_section,
                        valid=vm.group(0) if vm else None,
                        page=pno+1,
                        coords=COORD_RE.findall(text),
                        text=re.sub(r'[ \t]+', ' ', text).strip(),
                        _order=notams.get(nid, {}).get('_order', order),
                        _score=score)
    out = sorted(notams.values(), key=lambda x: x['_order'])
    for o in out: o.pop('_score', None); o.pop('_order', None)
    return out

if __name__ == '__main__':
    src = sys.argv[1] if len(sys.argv) > 1 else 'BKK261123.pdf'
    data = extract(src)
    json.dump(data, open('notams_extracted.json', 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    print(f'추출 NOTAM {len(data)}건')
    # 구간별 집계
    from collections import Counter
    c = Counter(d['section'] for d in data)
    for k, v in c.most_common(): print(f'  {v:3}  {k}')
    print('\n--- 샘플 5건 ---')
    for d in data[:5]:
        print(f"[{d['nid']}] ({d['section']}) valid={d['valid']} coords={len(d['coords'])}")
        print('   ', d['text'][:140], '...')
