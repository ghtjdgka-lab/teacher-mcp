"""google-drive MCP 서버 — 드라이브 파일/폴더 + 문서(Docs) + 슬라이드(Slides).
인증은 기존 google-mcp 폴더의 credentials.json / token.json 재사용."""
import asyncio
import sys
from pathlib import Path

from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp import types

AUTH_DIR = Path(__file__).resolve().parents[2] / ".claude" / "google-mcp"
CRED_FILE = AUTH_DIR / "credentials.json"
TOKEN_FILE = AUTH_DIR / "token.json"
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/script.projects",
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/presentations",
]


def creds():
    c = None
    if TOKEN_FILE.exists():
        c = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
    if not c or not c.valid:
        if c and c.expired and c.refresh_token:
            c.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(str(CRED_FILE), SCOPES)
            c = flow.run_local_server(port=0)
        TOKEN_FILE.write_text(c.to_json())
    return c


def drive():
    return build("drive", "v3", credentials=creds())


def docs():
    return build("docs", "v1", credentials=creds())


def slides():
    return build("slides", "v1", credentials=creds())


# ---------- 드라이브 (파일/폴더) ----------

_MIME = {
    "folder": "application/vnd.google-apps.folder",
    "doc": "application/vnd.google-apps.document",
    "sheet": "application/vnd.google-apps.spreadsheet",
    "slides": "application/vnd.google-apps.presentation",
}


def list_files(query="", kind="", folder_id="", page_size=50):
    parts = ["trashed=false"]
    if query:
        parts.append(f"name contains '{query}'")
    if kind in _MIME:
        parts.append(f"mimeType='{_MIME[kind]}'")
    if folder_id:
        parts.append(f"'{folder_id}' in parents")
    r = drive().files().list(
        q=" and ".join(parts),
        fields="files(id,name,mimeType,modifiedTime,starred)",
        orderBy="folder,modifiedTime desc",
        pageSize=max(1, min(page_size, 200))).execute()
    return r.get("files", [])


def create_folder(name, parent_id="", color="", starred=False):
    body = {"name": name, "mimeType": _MIME["folder"]}
    if parent_id:
        body["parents"] = [parent_id]
    if color:
        body["folderColorRgb"] = color
    if starred:
        body["starred"] = True
    r = drive().files().create(body=body, fields="id,name,webViewLink").execute()
    return {"id": r["id"], "name": r["name"], "url": r.get("webViewLink")}


# ---------- 문서 (Docs) ----------

def create_doc(title):
    r = docs().documents().create(body={"title": title}).execute()
    did = r["documentId"]
    return {"id": did, "url": f"https://docs.google.com/document/d/{did}/edit"}


def _para_text(p):
    return "".join(e.get("textRun", {}).get("content", "") for e in p.get("elements", []))


def get_doc(doc_id):
    d = docs().documents().get(documentId=doc_id).execute()
    out = []
    for el in d.get("body", {}).get("content", []):
        if "paragraph" in el:
            out.append(_para_text(el["paragraph"]))
        elif "table" in el:
            for row in el["table"].get("tableRows", []):
                cells = []
                for c in row.get("tableCells", []):
                    txt = "".join(_para_text(ce["paragraph"]) for ce in c.get("content", [])
                                  if "paragraph" in ce)
                    cells.append(txt.strip())
                out.append(" | ".join(cells) + "\n")
    return "".join(out)


def docs_replace_text(doc_id, replacements):
    reqs = [{"replaceAllText": {"containsText": {"text": k, "matchCase": True},
                                "replaceText": v}}
            for k, v in replacements.items()]
    r = docs().documents().batchUpdate(documentId=doc_id, body={"requests": reqs}).execute()
    return sum(x.get("replaceAllText", {}).get("occurrencesChanged", 0)
              for x in r.get("replies", []))


# ---------- 슬라이드 (Slides) ----------

def create_presentation(title):
    r = slides().presentations().create(body={"title": title}).execute()
    pid = r["presentationId"]
    return {"id": pid, "url": f"https://docs.google.com/presentation/d/{pid}/edit"}


def get_presentation(pres_id):
    p = slides().presentations().get(presentationId=pres_id).execute()
    out = []
    for i, s in enumerate(p.get("slides", [])):
        texts = []
        for pe in s.get("pageElements", []):
            for te in pe.get("shape", {}).get("text", {}).get("textElements", []):
                c = te.get("textRun", {}).get("content", "").strip()
                if c:
                    texts.append(c)
        out.append(f"[{i}] {s.get('objectId')}  {' / '.join(texts)}")
    return "\n".join(out) or "(빈 프레젠테이션)"


def duplicate_slide(pres_id, slide_object_id):
    r = slides().presentations().batchUpdate(
        presentationId=pres_id,
        body={"requests": [{"duplicateObject": {"objectId": slide_object_id}}]}).execute()
    return r["replies"][0]["duplicateObject"]["objectId"]


def slides_replace_text(pres_id, replacements, slide_object_ids=None):
    reqs = []
    for k, v in replacements.items():
        rr = {"replaceAllText": {"containsText": {"text": k, "matchCase": True},
                                 "replaceText": v}}
        if slide_object_ids:
            rr["replaceAllText"]["pageObjectIds"] = slide_object_ids
        reqs.append(rr)
    r = slides().presentations().batchUpdate(
        presentationId=pres_id, body={"requests": reqs}).execute()
    return sum(x.get("replaceAllText", {}).get("occurrencesChanged", 0)
              for x in r.get("replies", []))


def slide_thumbnail(pres_id, slide_object_id, size="LARGE"):
    r = slides().presentations().pages().getThumbnail(
        presentationId=pres_id, pageObjectId=slide_object_id,
        thumbnailProperties_thumbnailSize=size).execute()
    return r.get("contentUrl")


# ---------- MCP ----------

S = {"type": "string"}
server = Server("google-drive")

TOOLS = [
    ("list_files", "구글 드라이브의 파일·폴더를 검색합니다.",
     [], {"query": {"type": "string", "description": "파일명 검색어. 비우면 최근 순 전체"},
      "kind": {"type": "string", "description": "folder/doc/sheet/slides 중 하나로 종류 제한. 비우면 전체"},
      "folder_id": {"type": "string", "description": "이 폴더 안만 검색"},
      "page_size": {"type": "integer", "description": "최대 개수(기본 50, 최대 200)"}}),
    ("create_folder", "구글 드라이브에 폴더를 만듭니다. 색상 RGB(예 FF7537)와 별표 지정 가능.",
     ["name"], {"name": S,
      "parent_id": {"type": "string", "description": "상위 폴더 ID. 비우면 내 드라이브 최상위"},
      "color": {"type": "string", "description": "폴더 색상 6자리 RGB 헥사(예: FF7537)"},
      "starred": {"type": "boolean", "description": "별표 표시 여부"}}),
    ("create_doc", "빈 구글 문서를 만듭니다. URL을 돌려줍니다.",
     ["title"], {"title": S}),
    ("get_doc", "구글 문서 본문을 텍스트로 읽습니다. 표는 셀을 ' | ' 로 구분해 한 줄씩 보여줍니다.",
     ["doc_id"], {"doc_id": S}),
    ("docs_replace_text", "구글 문서에서 지정한 문자열을 찾아 바꿉니다. 표 특정 칸은 그 칸에 넣어둔 자리표시자(예: {{금액}})를 바꾸는 식으로 씁니다.",
     ["doc_id", "replacements"],
     {"doc_id": S, "replacements": {"type": "object", "description": "{\"찾을문자열\": \"바꿀문자열\", ...}",
      "additionalProperties": {"type": "string"}}}),
    ("create_presentation", "빈 구글 슬라이드를 만듭니다. URL을 돌려줍니다.",
     ["title"], {"title": S}),
    ("get_presentation", "슬라이드 목록을 봅니다. 각 줄: [번호] 슬라이드ID  텍스트들.",
     ["presentation_id"], {"presentation_id": S}),
    ("duplicate_slide", "슬라이드 하나를 복제합니다. 새 슬라이드ID를 돌려줍니다. (디자인 복사 후 글자만 교체하는 용도)",
     ["presentation_id", "slide_object_id"],
     {"presentation_id": S, "slide_object_id": {"type": "string", "description": "get_presentation 이 보여준 슬라이드ID"}}),
    ("slides_replace_text", "슬라이드에서 지정한 문자열을 찾아 바꿉니다. slide_object_ids 를 주면 그 슬라이드들만.",
     ["presentation_id", "replacements"],
     {"presentation_id": S,
      "replacements": {"type": "object", "description": "{\"찾을문자열\": \"바꿀문자열\", ...}",
       "additionalProperties": {"type": "string"}},
      "slide_object_ids": {"type": "array", "items": S, "description": "제한할 슬라이드ID 목록. 비우면 전체"}}),
    ("slide_thumbnail", "슬라이드 한 장을 이미지로 렌더링한 URL을 돌려줍니다(미리보기).",
     ["presentation_id", "slide_object_id"],
     {"presentation_id": S, "slide_object_id": S,
      "size": {"type": "string", "description": "LARGE/MEDIUM/SMALL (기본 LARGE)"}}),
]


@server.list_tools()
async def list_tools():
    return [types.Tool(name=n, description=d,
                       inputSchema={"type": "object", "required": req, "properties": props})
            for n, d, req, props in TOOLS]


@server.call_tool()
async def call_tool(name, a):
    def t(x):
        return [types.TextContent(type="text", text=str(x))]

    if name == "list_files":
        fs = list_files(a.get("query", ""), a.get("kind", ""),
                        a.get("folder_id", ""), a.get("page_size", 50))

        def row(f):
            tag = "📁" if f["mimeType"] == _MIME["folder"] else "  "
            star = "★" if f.get("starred") else " "
            return f"{tag}{star} {f['name']} | {f['id']}"

        return t("\n".join(row(f) for f in fs) or "결과 없음")
    if name == "create_folder":
        r = create_folder(a["name"], a.get("parent_id", ""), a.get("color", ""),
                          bool(a.get("starred", False)))
        return t(f"만들었습니다.\nID: {r['id']}\n링크: {r['url']}")
    if name == "create_doc":
        r = create_doc(a["title"])
        return t(f"만들었습니다.\nID: {r['id']}\n링크: {r['url']}")
    if name == "get_doc":
        return t(get_doc(a["doc_id"]))
    if name == "docs_replace_text":
        return t(f"{docs_replace_text(a['doc_id'], a['replacements'])}곳 바꿈")
    if name == "create_presentation":
        r = create_presentation(a["title"])
        return t(f"만들었습니다.\nID: {r['id']}\n링크: {r['url']}")
    if name == "get_presentation":
        return t(get_presentation(a["presentation_id"]))
    if name == "duplicate_slide":
        return t(f"새 슬라이드ID: {duplicate_slide(a['presentation_id'], a['slide_object_id'])}")
    if name == "slides_replace_text":
        return t(f"{slides_replace_text(a['presentation_id'], a['replacements'], a.get('slide_object_ids'))}곳 바꿈")
    if name == "slide_thumbnail":
        return t(slide_thumbnail(a["presentation_id"], a["slide_object_id"], a.get("size", "LARGE")))
    raise ValueError(f"모르는 도구: {name}")


async def main():
    async with stdio_server() as (r, w):
        await server.run(r, w, server.create_initialization_options())


if __name__ == "__main__":
    if "--auth" in sys.argv:
        creds()
        print("인증 완료 - token.json 저장됨")
    else:
        asyncio.run(main())
