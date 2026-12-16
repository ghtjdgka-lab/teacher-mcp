"""google-sheets MCP 서버 — 스프레드시트 + 앱스 스크립트.
인증은 기존 google-mcp 폴더의 credentials.json / token.json 재사용."""
import asyncio
import json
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


def sheets():
    return build("sheets", "v4", credentials=creds())


def drive():
    return build("drive", "v3", credentials=creds())


def script():
    return build("script", "v1", credentials=creds())


# ---------- 스프레드시트 ----------

def create_spreadsheet(title, sheet_names=None):
    body = {"properties": {"title": title}}
    if sheet_names:
        body["sheets"] = [{"properties": {"title": n}} for n in sheet_names]
    r = sheets().spreadsheets().create(body=body, fields="spreadsheetId,spreadsheetUrl").execute()
    return {"spreadsheet_id": r["spreadsheetId"], "url": r["spreadsheetUrl"]}


def list_spreadsheets(query=""):
    q = "mimeType='application/vnd.google-apps.spreadsheet' and trashed=false"
    if query:
        q += f" and name contains '{query}'"
    r = drive().files().list(q=q, fields="files(id,name,modifiedTime)",
                             orderBy="modifiedTime desc", pageSize=30).execute()
    return r.get("files", [])


def get_sheet_names(sid):
    r = sheets().spreadsheets().get(spreadsheetId=sid, fields="sheets.properties.title").execute()
    return [s["properties"]["title"] for s in r.get("sheets", [])]


def get_sheet_data(sid, rng):
    r = sheets().spreadsheets().values().get(spreadsheetId=sid, range=rng).execute()
    return r.get("values", [])


def update_cells(sid, rng, values):
    r = sheets().spreadsheets().values().update(
        spreadsheetId=sid, range=rng, valueInputOption="USER_ENTERED",
        body={"values": values}).execute()
    return r.get("updatedCells", 0)


def append_rows(sid, rng, values):
    r = sheets().spreadsheets().values().append(
        spreadsheetId=sid, range=rng, valueInputOption="USER_ENTERED",
        insertDataOption="INSERT_ROWS", body={"values": values}).execute()
    return r.get("updates", {}).get("updatedCells", 0)


def clear_range(sid, rng):
    sheets().spreadsheets().values().clear(spreadsheetId=sid, range=rng).execute()
    return rng


def _sheet_gids(sid):
    meta = sheets().spreadsheets().get(
        spreadsheetId=sid, fields="sheets.properties(sheetId,title)").execute()
    return {s["properties"]["title"]: s["properties"]["sheetId"]
            for s in meta.get("sheets", [])}


def export_pdf(sid, titles=None, orientation="portrait"):
    gids = _sheet_gids(sid)
    want = titles or list(gids)
    base = f"https://docs.google.com/spreadsheets/d/{sid}/export?format=pdf"
    common = (f"&portrait={'true' if orientation == 'portrait' else 'false'}"
              "&size=A4&fitw=true&gridlines=false&sheetnames=false&printtitle=false"
              "&pagenumbers=false&fzr=true&top_margin=0.5&bottom_margin=0.5"
              "&left_margin=0.5&right_margin=0.5")
    out = []
    for tt in want:
        if tt not in gids:
            out.append(f"{tt}: (없는 탭)")
            continue
        out.append(f"{tt}\n{base}&gid={gids[tt]}{common}")
    return "\n\n".join(out)


def add_sheet(sid, title):
    if title in get_sheet_names(sid):
        return f"'{title}' 이미 있음 - 건너뜀"
    sheets().spreadsheets().batchUpdate(spreadsheetId=sid, body={"requests": [
        {"addSheet": {"properties": {"title": title}}}]}).execute()
    return f"'{title}' 탭 추가"


def delete_sheet(sid, title):
    meta = sheets().spreadsheets().get(
        spreadsheetId=sid, fields="sheets.properties(sheetId,title)").execute()
    hit = next((s["properties"]["sheetId"] for s in meta.get("sheets", [])
                if s["properties"]["title"] == title), None)
    if hit is None:
        return f"'{title}' 없음 - 건너뜀"
    sheets().spreadsheets().batchUpdate(spreadsheetId=sid, body={"requests": [
        {"deleteSheet": {"sheetId": hit}}]}).execute()
    return f"'{title}' 탭 삭제"


# ---------- 앱스 스크립트 ----------

def create_apps_script(title, spreadsheet_id=None):
    body = {"title": title}
    if spreadsheet_id:
        body["parentId"] = spreadsheet_id
    sid = script().projects().create(body=body).execute()["scriptId"]
    script().projects().updateContent(scriptId=sid, body={"files": [
        {"name": "appsscript", "type": "JSON", "source": json.dumps(
            {"timeZone": "Asia/Seoul", "exceptionLogging": "STACKDRIVER", "runtimeVersion": "V8"})},
        {"name": "코드", "type": "SERVER_JS", "source": "function myFunction() {\n}\n"},
    ]}).execute()
    return {"script_id": sid, "url": f"https://script.google.com/d/{sid}/edit"}


def get_apps_script(script_id):
    files = script().projects().getContent(scriptId=script_id).execute().get("files", [])
    out = []
    for f in files:
        ext = "gs" if f["type"] == "SERVER_JS" else ("html" if f["type"] == "HTML" else "json")
        out.append(f"// ===== {f['name']}.{ext} =====\n{f.get('source', '')}")
    return "\n\n".join(out) or "(빈 프로젝트)"


def update_apps_script(script_id, filename, source):
    # .html 로 끝나면 HTML 파일, 아니면 서버 스크립트(.gs)
    ftype = "HTML" if filename.lower().endswith(".html") else "SERVER_JS"
    name = filename[:-5] if ftype == "HTML" else filename  # 확장자 뺀 이름으로 저장
    files = script().projects().getContent(scriptId=script_id).execute().get("files", [])
    if not any(f["name"] == "appsscript" for f in files):
        files.append({"name": "appsscript", "type": "JSON",
                      "source": json.dumps({"timeZone": "Asia/Seoul", "exceptionLogging": "STACKDRIVER",
                                            "runtimeVersion": "V8"})})
    hit = False
    for f in files:
        if f["name"] == name:
            f["source"] = source
            f["type"] = ftype
            hit = True
    if not hit:
        files.append({"name": name, "type": ftype, "source": source})
    script().projects().updateContent(scriptId=script_id, body={"files": files}).execute()
    return f"{name} ({ftype})"


# ---------- MCP ----------

S = {"type": "string"}
server = Server("google-sheets")

TOOLS = [
    ("create_spreadsheet", "구글 스프레드시트를 새로 만듭니다. 만든 뒤 URL을 돌려줍니다.",
     ["title"], {"title": S, "sheet_names": {"type": "array", "items": S,
      "description": "만들 시트(탭) 이름 목록. 비우면 기본 시트 1개"}}),
    ("list_spreadsheets", "내 구글 드라이브의 스프레드시트를 검색합니다.",
     [], {"query": {"type": "string", "description": "파일명 검색어. 비우면 최근 순 전체"}}),
    ("get_sheet_names", "스프레드시트 안의 시트(탭) 이름을 모두 가져옵니다.",
     ["spreadsheet_id"], {"spreadsheet_id": S}),
    ("get_sheet_data", "시트에서 데이터를 읽습니다.",
     ["spreadsheet_id", "range"], {"spreadsheet_id": S,
      "range": {"type": "string", "description": "예: 시트1!A1:H50"}}),
    ("update_cells", "시트의 지정한 범위에 값을 씁니다.",
     ["spreadsheet_id", "range", "values"],
     {"spreadsheet_id": S, "range": S, "values": {"type": "array", "items": {"type": "array"}}}),
    ("append_rows", "시트 맨 아래에 행을 덧붙입니다.",
     ["spreadsheet_id", "range", "values"],
     {"spreadsheet_id": S, "range": S, "values": {"type": "array", "items": {"type": "array"}}}),
    ("clear_range", "시트의 지정한 범위를 비웁니다.",
     ["spreadsheet_id", "range"], {"spreadsheet_id": S, "range": S}),
    ("export_pdf", "탭을 인쇄용 PDF 링크로 만듭니다. titles 를 주면 그 탭들만, 비우면 전체. 링크를 열면 PDF가 받아지고 그대로 인쇄하면 됩니다.",
     ["spreadsheet_id"], {"spreadsheet_id": S,
      "titles": {"type": "array", "items": S, "description": "PDF로 뽑을 탭 이름 목록. 비우면 전체 탭"},
      "orientation": {"type": "string", "description": "portrait(기본) 또는 landscape"}}),
    ("add_sheet", "스프레드시트에 탭을 추가합니다. 같은 이름이 있으면 건너뜁니다.",
     ["spreadsheet_id", "title"], {"spreadsheet_id": S, "title": S}),
    ("delete_sheet", "스프레드시트에서 탭을 이름으로 삭제합니다. 없으면 건너뜁니다.",
     ["spreadsheet_id", "title"], {"spreadsheet_id": S, "title": S}),
    ("create_apps_script", "앱스 스크립트 프로젝트를 새로 만듭니다. spreadsheet_id를 주면 그 시트에 연결된 스크립트로 만듭니다.",
     ["title"], {"title": S, "spreadsheet_id": S}),
    ("get_apps_script", "앱스 스크립트 프로젝트의 코드를 전부 읽어옵니다.",
     ["script_id"], {"script_id": {"type": "string",
      "description": "스크립트 편집기 URL의 /d/ 와 /edit 사이 값"}}),
    ("update_apps_script", "앱스 스크립트 파일 하나를 통째로 새 코드로 바꿉니다. 없으면 새로 만듭니다. 파일명이 .html로 끝나면 HTML 파일로 만듭니다.",
     ["script_id", "filename", "source"],
     {"script_id": S, "filename": {"type": "string", "description": "파일명. 예: 코드 또는 사이드바.html"},
      "source": {"type": "string", "description": "새 소스 코드 전체"}}),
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

    if name == "create_spreadsheet":
        r = create_spreadsheet(a["title"], a.get("sheet_names"))
        return t(f"만들었습니다.\nID: {r['spreadsheet_id']}\n링크: {r['url']}")
    if name == "list_spreadsheets":
        fs = list_spreadsheets(a.get("query", ""))
        return t("\n".join(f"{f['name']} | {f['id']}" for f in fs) or "결과 없음")
    if name == "get_sheet_names":
        return t(json.dumps(get_sheet_names(a["spreadsheet_id"]), ensure_ascii=False))
    if name == "get_sheet_data":
        return t(json.dumps(get_sheet_data(a["spreadsheet_id"], a["range"]),
                            ensure_ascii=False, indent=2))
    if name == "update_cells":
        return t(f"{update_cells(a['spreadsheet_id'], a['range'], a['values'])}개 셀 수정")
    if name == "append_rows":
        return t(f"{append_rows(a['spreadsheet_id'], a['range'], a['values'])}개 셀 추가")
    if name == "clear_range":
        return t(f"{clear_range(a['spreadsheet_id'], a['range'])} 비움")
    if name == "export_pdf":
        return t(export_pdf(a["spreadsheet_id"], a.get("titles"),
                            a.get("orientation", "portrait")))
    if name == "add_sheet":
        return t(add_sheet(a["spreadsheet_id"], a["title"]))
    if name == "delete_sheet":
        return t(delete_sheet(a["spreadsheet_id"], a["title"]))
    if name == "create_apps_script":
        r = create_apps_script(a["title"], a.get("spreadsheet_id"))
        return t(f"만들었습니다.\n스크립트 ID: {r['script_id']}\n링크: {r['url']}")
    if name == "get_apps_script":
        return t(get_apps_script(a["script_id"]))
    if name == "update_apps_script":
        return t(f"{update_apps_script(a['script_id'], a['filename'], a['source'])} 저장 완료")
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
