#!/usr/bin/env python3
"""dist/ 결과물 검증 스크립트 (개발용).

- 내부 링크(/...)가 실제 파일로 이어지는지
- 템플릿 변수({{...}})가 남아 있지 않은지
- rss.xml / sitemap.xml 이 올바른 XML인지
- HTML 태그 짝이 맞는지(간단 검사)
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
        "meta", "param", "source", "track", "wbr"}


class Checker(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list = []
        self.errors: list = []

    def handle_starttag(self, tag, attrs):
        if tag not in VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if not self.stack:
            self.errors.append("여분의 닫는 태그 </%s>" % tag)
            return
        if self.stack[-1] == tag:
            self.stack.pop()
            return
        if tag in self.stack:
            while self.stack and self.stack[-1] != tag:
                self.errors.append("닫히지 않은 <%s>" % self.stack.pop())
            if self.stack:
                self.stack.pop()
        else:
            self.errors.append("짝 없는 </%s>" % tag)


def target_for(href: str) -> Path | None:
    if href.startswith("http") or href.startswith("mailto:") or href.startswith("#"):
        return None
    path = href.split("#")[0].split("?")[0]
    if not path.startswith("/"):
        return None
    file = DIST / path.lstrip("/")
    if path.endswith("/"):
        return file / "index.html"
    return file


def main() -> int:
    problems: list = []
    pages = sorted(DIST.rglob("*.html"))
    if not pages:
        problems.append("HTML 결과물이 없습니다.")

    for page in pages:
        text = page.read_text(encoding="utf-8")
        rel = page.relative_to(DIST)
        if "{{" in text or "}}" in text:
            problems.append("%s: 템플릿 변수가 남아 있음" % rel)
        checker = Checker()
        checker.feed(text)
        checker.close()
        for err in checker.errors + (["미닫힘: <%s>" % t for t in checker.stack]):
            problems.append("%s: %s" % (rel, err))

        for attr in ('href="', 'src="'):
            for chunk in text.split(attr)[1:]:
                value = chunk.split('"', 1)[0]
                target = target_for(value)
                if target is not None and not target.exists():
                    problems.append("%s: 깨진 링크 %s" % (rel, value))

    for name in ("rss.xml", "sitemap.xml"):
        path = DIST / name
        if not path.exists():
            problems.append("%s 없음" % name)
            continue
        try:
            ET.parse(path)
        except ET.ParseError as exc:
            problems.append("%s: XML 오류 %s" % (name, exc))

    if (DIST / "index.html").exists():
        home = (DIST / "index.html").read_text(encoding="utf-8")
        for must in ("moneycalai.com", "오늘의 시그널", "본문으로 건너뛰기"):
            if must not in home:
                problems.append("홈에 '%s' 없음" % must)

    if problems:
        print("문제 %d건" % len(problems))
        for p in problems:
            print(" -", p)
        return 1
    print("검증 통과: %d개 HTML, rss.xml, sitemap.xml" % len(pages))
    return 0


if __name__ == "__main__":
    sys.exit(main())
