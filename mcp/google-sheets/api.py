import os
from pathlib import Path
from dotenv import load_dotenv
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
import json

load_dotenv(Path(__file__).parent.parent.parent / ".env")

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/script.projects",
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/presentations",
]

TOKEN_FILE = Path(__file__).parent / "token.json"
CLIENT_CONFIG = {
    "installed": {
        "client_id": os.environ["GOOGLE_CLIENT_ID"],
        "client_secret": os.environ["GOOGLE_CLIENT_SECRET"],
        "redirect_uris": ["urn:ietf:wg:oauth:2.0:oob", "http://localhost"],
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": "https://oauth2.googleapis.com/token",
    }
}


def _creds():
    creds = None
    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_config(CLIENT_CONFIG, SCOPES)
            creds = flow.run_local_server(port=0)
        TOKEN_FILE.write_text(creds.to_json())
    return creds


def _sheets():
    return build("sheets", "v4", credentials=_creds())


def _drive():
    return build("drive", "v3", credentials=_creds())


def _script():
    return build("script", "v1", credentials=_creds())


def get_sheet_data(spreadsheet_id: str, range_: str) -> list[list]:
    result = (
        _sheets().spreadsheets().values()
        .get(spreadsheetId=spreadsheet_id, range=range_)
        .execute()
    )
    return result.get("values", [])


def get_sheet_names(spreadsheet_id: str) -> list[str]:
    result = (
        _sheets().spreadsheets()
        .get(spreadsheetId=spreadsheet_id, fields="sheets.properties.title")
        .execute()
    )
    return [s["properties"]["title"] for s in result.get("sheets", [])]


def add_sheet(spreadsheet_id: str, title: str, index: int | None = None) -> dict:
    """스프레드시트에 새 시트(탭)를 추가한다. 이미 같은 이름이 있으면 건너뛴다."""
    if title in get_sheet_names(spreadsheet_id):
        return {"status": "exists", "title": title}

    props: dict = {"title": title}
    if index is not None:
        props["index"] = index

    result = (
        _sheets().spreadsheets()
        .batchUpdate(
            spreadsheetId=spreadsheet_id,
            body={"requests": [{"addSheet": {"properties": props}}]},
        )
        .execute()
    )
    new_props = result["replies"][0]["addSheet"]["properties"]
    return {"status": "created", "title": new_props["title"], "sheet_id": new_props["sheetId"]}


def delete_sheet(spreadsheet_id: str, title: str) -> dict:
    """이름으로 시트(탭)를 삭제한다."""
    meta = (
        _sheets().spreadsheets()
        .get(spreadsheetId=spreadsheet_id, fields="sheets.properties")
        .execute()
    )
    for s in meta.get("sheets", []):
        if s["properties"]["title"] == title:
            _sheets().spreadsheets().batchUpdate(
                spreadsheetId=spreadsheet_id,
                body={"requests": [{"deleteSheet": {"sheetId": s["properties"]["sheetId"]}}]},
            ).execute()
            return {"status": "deleted", "title": title}
    return {"status": "not_found", "title": title}


def update_cells(spreadsheet_id: str, range_: str, values: list[list]) -> dict:
    body = {"values": values}
    result = (
        _sheets().spreadsheets().values()
        .update(
            spreadsheetId=spreadsheet_id,
            range=range_,
            valueInputOption="USER_ENTERED",
            body=body,
        )
        .execute()
    )
    return {"updated_cells": result.get("updatedCells", 0), "range": result.get("updatedRange", "")}


def append_rows(spreadsheet_id: str, range_: str, values: list[list]) -> dict:
    body = {"values": values}
    result = (
        _sheets().spreadsheets().values()
        .append(
            spreadsheetId=spreadsheet_id,
            range=range_,
            valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS",
            body=body,
        )
        .execute()
    )
    return {"updated_cells": result.get("updates", {}).get("updatedCells", 0)}


def clear_range(spreadsheet_id: str, range_: str) -> dict:
    _sheets().spreadsheets().values().clear(
        spreadsheetId=spreadsheet_id, range=range_
    ).execute()
    return {"status": "cleared", "range": range_}


def list_spreadsheets(query: str = "") -> list[dict]:
    q = "mimeType='application/vnd.google-apps.spreadsheet'"
    if query:
        q += f" and name contains '{query}'"
    result = (
        _drive().files()
        .list(q=q, fields="files(id,name,modifiedTime)", orderBy="modifiedTime desc", pageSize=50)
        .execute()
    )
    return result.get("files", [])


def get_apps_script(script_id: str) -> str:
    result = _script().projects().getContent(scriptId=script_id).execute()
    files = result.get("files", [])
    output = []
    for f in files:
        output.append(f"// === {f['name']}.{f['type']} ===")
        output.append(f.get("source", ""))
    return "\n\n".join(output)


def delete_file(file_id: str) -> dict:
    _drive().files().delete(fileId=file_id).execute()
    return {"status": "deleted", "file_id": file_id}


def update_apps_script(script_id: str, filename: str, source: str, file_type: str = "") -> dict:
    """앱스스크립트 파일을 수정하거나 새로 만든다.

    file_type 을 비워두면 파일명으로 판단한다 — 이름이 .html 로 끝나면 HTML,
    아니면 SERVER_JS. (예전에는 무조건 SERVER_JS 로 만들어서 HTML 파일을
    API로 새로 못 만드는 문제가 있었다.)
    """
    name = filename
    if file_type:
        ftype = file_type.upper()
    elif filename.lower().endswith(".html"):
        ftype, name = "HTML", filename[:-5]
    elif filename.lower().endswith(".gs"):
        ftype, name = "SERVER_JS", filename[:-3]
    else:
        ftype = "SERVER_JS"

    current = _script().projects().getContent(scriptId=script_id).execute()
    files = current.get("files", [])
    updated = False
    for f in files:
        if f["name"] == name:
            f["source"] = source
            f["type"] = ftype
            updated = True
            break
    if not updated:
        files.append({"name": name, "type": ftype, "source": source})
    filename = name
    _script().projects().updateContent(
        scriptId=script_id, body={"files": files}
    ).execute()
    return {"status": "updated", "file": filename}
