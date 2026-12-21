#!/usr/bin/env python3
"""ui-scenario.drawio 검사기.

렌더러 없이 확인할 수 있는 것만 본다 — id 중복, 끊긴 화살표, 도형 겹침,
페이지 밖으로 나간 것. **글자가 칸을 넘치는지는 여기서 알 수 없다.**

    python3 docs/design/ui-scenario/_seed/check.py docs/design/ui-scenario/ui-scenario.drawio
"""
import sys
import xml.etree.ElementTree as ET

# 일부러 겹쳐 그리는 것 — 껍데기 해부도(E)와, 자식을 감싸는 테두리(_o) · 덧댄 판(_ovl)
OVERLAP_EXEMPT_PAGES = ("E.",)
OVERLAP_EXEMPT_SUFFIX = ("_o", "_ovl")


def rects(diagram):
    out = []
    for c in diagram.findall(".//mxCell"):
        cid = c.get("id", "")
        if c.get("vertex") != "1" or cid.endswith(OVERLAP_EXEMPT_SUFFIX):
            continue
        g = c.find("mxGeometry")
        if g is None:
            continue
        out.append((cid, float(g.get("x", 0)), float(g.get("y", 0)),
                    float(g.get("width", 0)), float(g.get("height", 0))))
    return out


def overlaps(a, b):
    return not (a[1] + a[3] <= b[1] or b[1] + b[3] <= a[1]
                or a[2] + a[4] <= b[2] or b[2] + b[4] <= a[2])


def main(path):
    tree = ET.parse(path)
    problems = 0
    for d in tree.getroot().findall("diagram"):
        name = d.get("name", "")
        cells = d.findall(".//mxCell")

        seen, dup = set(), []
        for c in cells:
            cid = c.get("id")
            if cid in seen:
                dup.append(cid)
            seen.add(cid)

        dangling = [
            (c.get("id"), k, c.get(k))
            for c in cells if c.get("edge") == "1"
            for k in ("source", "target") if c.get(k) not in seen
        ]

        rs = rects(d)
        ov = []
        if not name.startswith(OVERLAP_EXEMPT_PAGES):
            ov = [(rs[i][0], rs[j][0]) for i in range(len(rs)) for j in range(i + 1, len(rs))
                  if overlaps(rs[i], rs[j])]

        m = d.find(".//mxGraphModel")
        pw, ph = float(m.get("pageWidth")), float(m.get("pageHeight"))
        outside = [r[0] for r in rs if r[1] + r[3] > pw or r[2] + r[4] > ph]

        n = len(dup) + len(dangling) + len(ov) + len(outside)
        problems += n
        mark = "OK " if n == 0 else "!! "
        print(f"{mark}{name:<20} cells={len(cells):>3} "
              f"중복={len(dup)} 끊김={len(dangling)} 겹침={len(ov)} 페이지밖={len(outside)}")
        for label, items in (("중복 id", dup), ("끊긴 화살표", dangling),
                             ("겹침", ov), ("페이지 밖", outside)):
            if items:
                print(f"     {label}: {items[:8]}{' …' if len(items) > 8 else ''}")

    print(f"\n문제 합계 {problems}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1
                  else "docs/design/ui-scenario/ui-scenario.drawio"))
