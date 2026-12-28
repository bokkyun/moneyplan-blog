# moneyplan-blog

`https://moneyplan.ai.kr` — KIS 시그널 종목을 재무제표로 검증하는 정적 블로그입니다.

- 마크다운 글 한 개를 `posts/`에 넣고 `python3 build.py`를 실행하면
  HTML · RSS · sitemap이 함께 만들어집니다.
- 빌드에 필요한 것은 **Python 3.9+ 표준 라이브러리**입니다. 썸네일까지 새로 만들 때만
  Pillow(선택)를 씁니다 — 없으면 경고만 남기고 빌드는 그대로 진행됩니다.
- Cloudflare Pages에서 `python3 build.py` → 출력 디렉토리 `dist`로 연결하면 끝입니다.

## 폴더 구조

```
moneyplan-blog/
├─ build.py              # 정적 사이트 생성기 (표준 라이브러리만)
├─ site.json             # 사이트 이름·주소·머니캘 홍보 문구
├─ posts/                # 글 (마크다운, frontmatter 필수)
│  └─ _example-post.md   # 형식 예시 (파일명이 _로 시작하면 빌드 제외)
├─ pages/                # 고정 페이지 → /<slug>/
│  └─ about.md           # /about/
├─ data/
│  └─ signals.json       # 홈 상단 '오늘의 시그널' 보드 데이터
├─ templates/
│  ├─ base.html          # 공통 레이아웃 (head, 배너, 헤더, 푸터)
│  ├─ index.html         # 홈
│  ├─ post.html          # 글
│  ├─ list.html          # /posts/ 전체 목록
│  ├─ page.html          # 고정 페이지
│  ├─ 404.html
│  └─ partials/
│     ├─ banner-top.html     # 상단 머니캘 배너
│     ├─ cta-moneycal.html   # 하단 머니캘 CTA
│     ├─ site-header.html
│     ├─ site-footer.html
│     ├─ signal-board.html
│     └─ post-card.html
├─ static/
│  ├─ css/style.css      # 디자인 (색·타이포는 :root 변수만 고치면 됨)
│  ├─ js/main.js         # 모바일 메뉴 등 최소 스크립트
│  └─ img/               # favicon.svg, og-cover.png, thumbs/<slug>.png
├─ scripts/
│  ├─ gen_thumbs.py      # 글 썸네일 생성기 (모든 글이 같은 디자인)
│  └─ fonts/             # Noto Sans KR Bold/Regular (OFL)
└─ dist/                 # 빌드 결과 (커밋해 두면 빌드 없이도 서빙 가능)
```

## 글 쓰기

`posts/`에 `2026-12-09-종목슬러그.md` 형식으로 저장합니다.

```markdown
---
title: 삼성전자 — HBM4 기대와 3분기 실적 사이
slug: samsung-electronics-hbm4
date: 2026-12-09
description: 한두 문장 요약. 홈 카드·검색 결과·RSS에 그대로 쓰입니다.
tags: [반도체, HBM, 실적]
draft: false
---

## 오늘 시그널에 잡힌 이유
...
```

| 필드 | 필수 | 설명 |
| --- | --- | --- |
| `title` | ✅ | 글 제목 |
| `date` | ✅ | `YYYY-MM-DD` (정렬 기준) |
| `slug` | 권장 | URL. 영문 소문자·숫자·`-`. 없으면 파일명 사용 |
| `description` | 권장 | 요약(없으면 본문 첫 문단에서 자동 추출) |
| `tags` | 선택 | `[태그1, 태그2]` 또는 `- 태그` 목록 |
| `updated` | 선택 | 수정일 (sitemap·JSON-LD에 반영) |
| `draft` | 선택 | `true`면 발행하지 않음 |

`_`로 시작하는 파일은 빌드에서 완전히 제외됩니다(예시·메모용).

### 마크다운에서 쓸 수 있는 것

- 제목 `##`, 목록, 인용 `>`, 구분선, 코드 블록, 이미지, 링크
- **표** — 종목 분석용 스타일이 자동 적용됩니다(`| 항목 | 값 |`)
- **표 단위** — 표 바로 윗줄에 `단위: 억 원` 한 줄을 두면 표 위 오른쪽에 작은 회색 캡션으로 붙습니다.
  행 라벨에 `매출액(억 원)`처럼 단위를 반복해 붙이지 마세요(휴대폰에서 라벨이 한 글자씩
  쪼개집니다). 단위가 섞인 표(매출은 조 원, 이익은 억 원)는 라벨에 단위를 남깁니다.
  캡션과 같은 단위가 행 라벨·열 머리에 붙어 있으면 빌드가 그 단위만 떼어 냅니다.

  ```
  단위: 억 원

  | 구분 | 2023 | 2024 |
  | --- | ---: | ---: |
  | 매출액 | 5,944 | 7,417 |
  ```
- **배지** — `{badge:매수:pos}` → 초록, `:neg` 빨강, `:warn` 주황,
  `:info` 파랑, `:neutral` 회색
- 원본 HTML 블록도 그대로 통과합니다(차트 임베드 등).

## 빌드

```bash
python3 build.py     # dist/ 재생성
```

결과물: `dist/index.html`, `dist/posts/<slug>/index.html`, `dist/posts/index.html`,
`dist/about/index.html`, `dist/404.html`, `dist/rss.xml`, `dist/sitemap.xml`,
`dist/robots.txt`, `dist/_headers`(Cloudflare Pages 캐시·보안 헤더).

## 3줄 요약 · 목차 · FAQ (글마다 필수)

frontmatter에 `summary`(3줄)와 `faq`(3~5개)를 적으면 빌드가 자동으로 넣습니다.

```yaml
description: "종목명 주가 전망 — 핵심 숫자 2~3개와 쟁점을 70~160자로"
summary:
  - 가장 중요한 실적 숫자 한 문장
  - 재무구조·밸류에이션 한 문장
  - 남은 변수·다음 일정 한 문장
faq:
  - 종목명 배당금은 얼마인가요? :: 주당 ○○원이며 기준일은 ○월 ○일입니다.
  - 종목명 주가는 왜 내렸나요? :: 본문 숫자로 한두 문장.
```

- **3줄 요약**: 제목·리드 아래 박스로 표시됩니다.
- **목차**: 본문 `##` 제목을 모아 자동 생성됩니다(`#sec-1`, `#sec-2` … 앵커, FAQ 포함).
- **FAQ**: 본문 끝(머니캘 CTA 앞)에 접이식으로 표시되고, `FAQPage` JSON-LD가 함께 들어갑니다.
  질문과 답은 ` :: `로 구분합니다. 질문은 실제 검색어처럼 씁니다.
- `check.py`는 글마다 3줄 요약·FAQ가 있는지, description이 70~160자인지 검사합니다.
  검색 결과에는 description 앞부분만 보이므로 핵심 숫자를 앞에 씁니다.

## SEO — 구조화 데이터와 관련글

- 글마다 JSON-LD 세 블록을 넣습니다: `BlogPosting`(headline·description·datePublished·
  dateModified·author·publisher/logo·image·mainEntityOfPage) + `BreadcrumbList`(홈 ›
  종목 분석 › 글 제목) + `FAQPage`(frontmatter `faq`). JSON은 `build.py`의 `jsonld_script()`가
  만들며, 템플릿 검사(check.py)의 `}}` 오인을 막으려 중첩 닫는 괄호 사이에 공백을 둡니다
  (JSON 의미는 같음).
- 글 페이지에는 `canonical`, `og:type=article`, 절대 URL `og:image`, `article:published_time`
  ·`modified_time`·`section`·`tag`, `meta robots`, `twitter:card`가 들어가고, 본문 위에
  보이는 breadcrumb(`홈 › 종목 분석 › 글 제목`)이 붙습니다.
- 글 하단(이전/다음 글 아래, 댓글 위)에 **관련 종목분석** 카드 4개가 자동으로 붙습니다.
  `Site.related_posts()`가 태그 토큰이 겹치는 글을 먼저 고르고(일반 태그 주가·실적·배당 등은
  제외, HBM4·HBM4E 같은 영문 토큰은 일부 일치 허용), 모자라면 최신 글로 채웁니다.
  디자인은 `static/css/style.css`의 `/* 관련 종목분석 */` 블록, 마크업은
  `templates/partials/related-posts.html`입니다.

## 썸네일 (모든 글 공통 디자인)

글마다 디자인은 같고 제목 글자만 바뀌는 1200x630 썸네일을 만듭니다.
`build.py`가 자동으로 호출하므로 **새 글을 쓰고 `python3 build.py`만 돌리면**
`static/img/thumbs/<slug>.png`가 함께 생기고, 홈 '최근 분석' 카드와
글의 `og:image`·`twitter:image`·JSON-LD `image`에 자동으로 들어갑니다.

```bash
python3 scripts/gen_thumbs.py            # 제목이 바뀌었거나 파일이 없을 때만 생성
python3 scripts/gen_thumbs.py --force    # 전체 재생성
python3 build.py --force-thumbs          # 빌드하면서 전체 재생성
```

- 증분 판단은 `static/img/thumbs/.manifest.json`(slug → title)으로 합니다.
- 디자인을 바꾸려면 `scripts/gen_thumbs.py`의 색·레이아웃 상수와
  `DESIGN_VERSION`을 함께 올리세요(올리면 다음 빌드에서 전체 재생성).
- Pillow 가 필요합니다(`pip install pillow`). 없으면 경고만 남기고 나머지
  빌드는 그대로 진행됩니다. 한글 폰트는 `scripts/fonts/`에 들어 있어
  다른 PC·서버에서도 글자가 깨지지 않습니다.

## 홈 상단 '오늘의 시그널' 보드

`data/signals.json`을 고치면 홈 상단 보드가 바뀝니다. 매일 스캔 결과를 이 파일에
쓰고 다시 빌드하면 됩니다.

```json
{
  "updated_at": "2026-12-09",
  "source": "KIS 시그널 스캐너",
  "items": [
    { "name": "리더스코스메틱", "code": "016100", "signals": 5, "note": "부채비율 41%" },
    { "name": "대한유화", "code": "006650", "signals": 4, "note": "영업이익 흑자 전환" }
  ]
}
```

`items`가 비어 있으면 "준비 중" 안내가 대신 나옵니다.

## 댓글 (로그인 없이 닉네임 + 비밀번호)

글 하단에 붙는 댓글입니다. 독자는 가입·로그인 없이 닉네임·비밀번호·내용만 쓰고,
자기 댓글은 같은 비밀번호로 지울 수 있습니다.

- 파일: `templates/partials/comments.html`(마크업) · `static/js/comments.js`(동작) ·
  `static/css/style.css`의 `/* 댓글 */` 블록. `templates/post.html`의 `{{comments}}`가 넣습니다.
- 저장: Supabase 프로젝트 `the_first_project`(`qrucuqdehrdqgsunfwfd`)의 `public.blog_comments`
  - 공개 조회는 `public.blog_comments_public` 뷰 — `password_hash`는 어떤 경로로도 조회되지 않습니다.
  - 쓰기는 anon 키로 허용(RLS `blog_comments_insert`), 원본 테이블 SELECT 정책은 없음,
    삭제는 `delete_blog_comment(comment_id, pw_hash)` RPC가 비밀번호 해시가 맞을 때만 처리.
- 비밀번호는 브라우저에서 **PBKDF2-SHA256(150,000회, salt=댓글 id)** 로 해시해 보냅니다.
  원문은 서버로 가지 않고, 해시도 화면에 다시 나오지 않습니다.
- 프론트에는 공개 키(`sb_publishable_…`)만 있습니다. **`SUPABASE_SERVICE_ROLE_KEY`는 절대 넣지 마세요.**
- 캐시: `comments.js`를 고치면 `templates/partials/comments.html`의 `?v=` 숫자를,
  CSS를 고치면 `build.py`의 `css_href` 버전을 함께 올리고 빌드하세요.
- 끄기: `templates/post.html`에서 `{{comments}}` 한 줄을 지우고 빌드.
- 관리자로 지우기: Supabase 대시보드 → SQL Editor

```sql
select id, slug, author, content, created_at from public.blog_comments_public order by created_at desc;
delete from public.blog_comments where id = '<댓글 id>';
```

## 디자인 바꾸기

- 색·폰트: `static/css/style.css`의 `:root` 변수
- 머니캘 배너 문구·링크: `site.json`의 `promo`
- 사이트 이름·설명·주소: `site.json`의 `site`

## Cloudflare Pages 배포 설정

| 항목 | 값 |
| --- | --- |
| Build command | `python3 build.py` |
| Build output directory | `dist` |
| 환경 변수 | 없음 |
| 커스텀 도메인 | `moneyplan.ai.kr` |

빌드 command를 비우고 커밋된 `dist/`를 그대로 서빙해도 됩니다.

## 종목 글 구성 (2026-12-28부터)

쉬운 내용으로 시작해 내려갈수록 자세해지게 쓴다.

1. 제목 → `hook`(궁금한 한 줄) → `thumb`(지시봉 차트 컷). 그림은 `scripts/heroes.json`에 수치를 넣고 `python scripts/gen_hero.py <slug>`로 만든다.
2. `easy`(질문 :: 답 4개): 무슨 회사 / 왜 눈에 띄었나 / 지금 가격은 어디쯤 / 조심할 점. 전문용어 없이 두 문장 이내.
3. `<p class="level"><b>1단계</b> 차트로 보기</p>`: 차트 분석, 신호
4. `2단계` 주가와 실적 보기 (3줄 요약은 이 앞에 자동으로 들어간다)
5. `3단계` 더 깊이 보기: 사업, 리스크, 확인할 것, 고른 이유, 정리

돌파 전 종목은 그림과 글에 "관심 구간(돌파 전)"이라고 쓰고 눌림목이라고 하지 않는다.
