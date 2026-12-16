import os
import uuid
from pathlib import Path
from dotenv import load_dotenv
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build

load_dotenv(Path(__file__).parent.parent.parent / ".env")

SCOPES = [
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/script.projects",
    "https://www.googleapis.com/auth/documents",
    "https://www.googleapis.com/auth/presentations",
]

TOKEN_FILE = Path(__file__).parent.parent / "google-sheets" / "token.json"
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


def _drive():
    return build("drive", "v3", credentials=_creds())


def _docs():
    return build("docs", "v1", credentials=_creds())


def get_document(document_id: str) -> dict:
    """구글독스 문서의 원본 구조(JSON)를 가져옵니다. 표 셀 등에 정확한 위치(index)로 글자를 써넣기 전에 구조 파악용으로 씁니다."""
    return _docs().documents().get(documentId=document_id).execute()


def batch_update(document_id: str, requests: list[dict]) -> dict:
    """구글독스 Docs API batchUpdate 요청을 그대로 실행합니다 (insertText, replaceAllText 등).
    여러 삽입을 한 번에 넣을 때는 문서 뒤쪽(큰 index)부터 앞쪽(작은 index) 순서로 requests를 정렬해야
    앞의 삽입이 뒤 index를 밀어내는 부작용을 피할 수 있습니다."""
    return _docs().documents().batchUpdate(documentId=document_id, body={"requests": requests}).execute()


def _slides():
    return build("slides", "v1", credentials=_creds())


def _new_id(prefix: str) -> str:
    """Slides API objectId 규칙([a-zA-Z0-9_-], 5~50자)에 맞는 새 ID."""
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def create_presentation(title: str, folder_id: str = "") -> dict:
    """빈 구글 슬라이드를 새로 만듭니다. folder_id를 주면 그 폴더로 옮깁니다."""
    pres = _slides().presentations().create(body={"title": title}).execute()
    pid = pres["presentationId"]
    if folder_id:
        move_file(pid, folder_id)
    return {
        "presentationId": pid,
        "title": pres.get("title"),
        "url": f"https://docs.google.com/presentation/d/{pid}/edit",
        "slides": [s["objectId"] for s in pres.get("slides", [])],
    }


def copy_presentation(presentation_id: str, new_title: str = "", folder_id: str = "") -> dict:
    """기존 프레젠테이션을 복사합니다. 디자인을 그대로 두고 텍스트만 바꿀 때 원본을 지키는 용도."""
    body: dict = {}
    if new_title:
        body["name"] = new_title
    if folder_id:
        body["parents"] = [folder_id]
    copied = (
        _drive().files()
        .copy(fileId=presentation_id, body=body, fields="id,name", supportsAllDrives=True)
        .execute()
    )
    return {
        "presentationId": copied["id"],
        "title": copied["name"],
        "url": f"https://docs.google.com/presentation/d/{copied['id']}/edit",
    }


def get_presentation(presentation_id: str) -> dict:
    """프레젠테이션 원본 구조(JSON)를 그대로 가져옵니다. 크기가 매우 클 수 있음."""
    return _slides().presentations().get(presentationId=presentation_id).execute()


def _element_text(element: dict) -> str:
    text = element.get("shape", {}).get("text", {})
    parts = [
        te["textRun"]["content"]
        for te in text.get("textElements", [])
        if "textRun" in te
    ]
    return "".join(parts).strip()


def _describe_element(element: dict, indent: str = "    ") -> list[str]:
    lines = []
    oid = element.get("objectId", "?")
    if "shape" in element:
        ph = element["shape"].get("placeholder", {})
        kind = ph.get("type", element["shape"].get("shapeType", "SHAPE"))
        body = _element_text(element).replace("\n", " / ")
        lines.append(f"{indent}[{kind}] {oid}: {body}" if body else f"{indent}[{kind}] {oid}: (빈 텍스트)")
    elif "table" in element:
        rows = element["table"].get("tableRows", [])
        lines.append(f"{indent}[TABLE] {oid}: {len(rows)}행 x {element['table'].get('columns', 0)}열")
        for r, row in enumerate(rows):
            cells = [
                _element_text(cell).replace("\n", " ")
                for cell in row.get("tableCells", [])
            ]
            lines.append(f"{indent}  {r}행: " + " | ".join(cells))
    elif "image" in element:
        lines.append(f"{indent}[IMAGE] {oid}")
    elif "elementGroup" in element:
        lines.append(f"{indent}[GROUP] {oid}")
        for child in element["elementGroup"].get("children", []):
            lines.extend(_describe_element(child, indent + "  "))
    else:
        lines.append(f"{indent}[기타] {oid}")
    return lines


def get_slides_outline(presentation_id: str) -> str:
    """슬라이드별 objectId·레이아웃·텍스트를 사람이 읽을 수 있게 요약합니다.
    텍스트 치환이나 서식 수정 전에 어떤 슬라이드의 어떤 요소를 건드릴지 정할 때 씁니다."""
    pres = _slides().presentations().get(presentationId=presentation_id).execute()
    layout_names = {
        lay["objectId"]: lay.get("layoutProperties", {}).get("displayName", "?")
        for lay in pres.get("layouts", [])
    }
    size = pres.get("pageSize", {})
    w = size.get("width", {}).get("magnitude")
    h = size.get("height", {}).get("magnitude")
    lines = [
        f"제목: {pres.get('title')}",
        f"프레젠테이션 ID: {presentation_id}",
        f"슬라이드 수: {len(pres.get('slides', []))} | 크기: {w}x{h} (EMU/PT)",
        "",
    ]
    for i, slide in enumerate(pres.get("slides", [])):
        layout_id = slide.get("slideProperties", {}).get("layoutObjectId", "")
        lines.append(f"슬라이드 {i} | {slide['objectId']} | 레이아웃: {layout_names.get(layout_id, '없음')}")
        for element in slide.get("pageElements", []):
            lines.extend(_describe_element(element))
        lines.append("")
    return "\n".join(lines)


def slides_batch_update(presentation_id: str, requests: list[dict]) -> dict:
    """Slides API batchUpdate 요청을 그대로 실행합니다."""
    return (
        _slides().presentations()
        .batchUpdate(presentationId=presentation_id, body={"requests": requests})
        .execute()
    )


def replace_slides_text(
    presentation_id: str,
    replacements: dict,
    page_object_ids: list[str] | None = None,
    match_case: bool = False,
) -> dict:
    """{찾을 문자열: 바꿀 문자열} 쌍을 한 번에 치환합니다. 디자인·서식은 그대로 유지됩니다.
    page_object_ids를 주면 해당 슬라이드에만 적용합니다."""
    requests = []
    for find, replace in replacements.items():
        req: dict = {
            "replaceAllText": {
                "containsText": {"text": find, "matchCase": match_case},
                "replaceText": replace,
            }
        }
        if page_object_ids:
            req["replaceAllText"]["pageObjectIds"] = page_object_ids
        requests.append(req)
    result = slides_batch_update(presentation_id, requests)
    changed = [
        r.get("replaceAllText", {}).get("occurrencesChanged", 0)
        for r in result.get("replies", [])
    ]
    return {
        "presentationId": presentation_id,
        "결과": [
            {"찾은문자열": find, "바꿈횟수": n}
            for find, n in zip(replacements.keys(), changed)
        ],
    }


_PLACEHOLDER_BY_LAYOUT = {
    "TITLE": ["CENTERED_TITLE", "SUBTITLE"],
    "TITLE_AND_BODY": ["TITLE", "BODY"],
    "TITLE_ONLY": ["TITLE"],
    "SECTION_HEADER": ["TITLE"],
    "SECTION_TITLE_AND_DESCRIPTION": ["TITLE", "BODY"],
    "ONE_COLUMN_TEXT": ["TITLE", "BODY"],
    "MAIN_POINT": ["TITLE"],
    "BIG_NUMBER": ["TITLE", "BODY"],
    "CAPTION_ONLY": ["BODY"],
}


def add_slide(
    presentation_id: str,
    layout: str = "TITLE_AND_BODY",
    title: str = "",
    body: str = "",
    insert_index: int | None = None,
) -> dict:
    """레이아웃을 지정해 슬라이드를 추가하고, 제목·본문 텍스트를 한 번에 넣습니다.
    layout: BLANK | TITLE | TITLE_AND_BODY | TITLE_ONLY | SECTION_HEADER |
            SECTION_TITLE_AND_DESCRIPTION | ONE_COLUMN_TEXT | MAIN_POINT | BIG_NUMBER | CAPTION_ONLY"""
    slide_id = _new_id("slide")
    create: dict = {
        "objectId": slide_id,
        "slideLayoutReference": {"predefinedLayout": layout},
    }
    if insert_index is not None:
        create["insertionIndex"] = insert_index

    ph_types = _PLACEHOLDER_BY_LAYOUT.get(layout, [])
    mappings, ph_ids = [], {}
    for ph_type in ph_types:
        ph_id = _new_id(ph_type.lower())
        ph_ids[ph_type] = ph_id
        mappings.append({
            "layoutPlaceholder": {"type": ph_type},
            "objectId": ph_id,
        })
    if mappings:
        create["placeholderIdMappings"] = mappings

    requests: list[dict] = [{"createSlide": create}]
    title_id = ph_ids.get("TITLE") or ph_ids.get("CENTERED_TITLE")
    body_id = ph_ids.get("BODY") or ph_ids.get("SUBTITLE")
    if title and title_id:
        requests.append({"insertText": {"objectId": title_id, "text": title}})
    if body and body_id:
        requests.append({"insertText": {"objectId": body_id, "text": body}})

    slides_batch_update(presentation_id, requests)
    return {
        "slideObjectId": slide_id,
        "placeholders": ph_ids,
        "url": f"https://docs.google.com/presentation/d/{presentation_id}/edit#slide=id.{slide_id}",
    }


def duplicate_slide(presentation_id: str, page_object_id: str, insert_index: int | None = None) -> dict:
    """슬라이드를 디자인 그대로 복제합니다. 기본은 원본 바로 뒤에 삽입."""
    new_id = _new_id("slide")
    requests: list[dict] = [{
        "duplicateObject": {
            "objectId": page_object_id,
            "objectIds": {page_object_id: new_id},
        }
    }]
    if insert_index is not None:
        requests.append({
            "updateSlidesPosition": {
                "slideObjectIds": [new_id],
                "insertionIndex": insert_index,
            }
        })
    slides_batch_update(presentation_id, requests)
    return {
        "newSlideObjectId": new_id,
        "url": f"https://docs.google.com/presentation/d/{presentation_id}/edit#slide=id.{new_id}",
    }


def get_slide_thumbnail(presentation_id: str, page_object_id: str, size: str = "LARGE") -> dict:
    """슬라이드 한 장의 미리보기 이미지 URL을 가져옵니다 (결과 확인용). size: LARGE | MEDIUM | SMALL"""
    result = (
        _slides().presentations().pages()
        .getThumbnail(
            presentationId=presentation_id,
            pageObjectId=page_object_id,
            thumbnailProperties_thumbnailSize=size,
        )
        .execute()
    )
    return result


def list_files(query: str = "", folder_id: str = "", mime_type: str = "") -> list[dict]:
    q_parts = ["trashed=false"]
    if folder_id:
        q_parts.append(f"'{folder_id}' in parents")
    if mime_type:
        q_parts.append(f"mimeType='{mime_type}'")
    if query:
        q_parts.append(f"name contains '{query}'")
    q = " and ".join(q_parts)
    result = (
        _drive().files()
        .list(
            q=q,
            fields="files(id,name,mimeType,modifiedTime,size,parents)",
            orderBy="folder,name",
            pageSize=100,
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
            corpora="allDrives",
        )
        .execute()
    )
    return result.get("files", [])


def list_folders(parent_id: str = "root") -> list[dict]:
    return list_files(folder_id=parent_id, mime_type="application/vnd.google-apps.folder")


def search_files(query: str) -> list[dict]:
    return list_files(query=query)


def get_file_info(file_id: str) -> dict:
    return (
        _drive().files()
        .get(
            fileId=file_id,
            fields="id,name,mimeType,modifiedTime,size,parents,webViewLink",
            supportsAllDrives=True,
        )
        .execute()
    )


# 드라이브 폴더 색상 팔레트 24색 — about.get(folderColorPalette)가 실제로 돌려준 값 (2026-08-08 확인).
# 팔레트에 없는 색을 보내면 드라이브가 임의로 가까운 색으로 바꿔버리므로 여기서 먼저 검증한다.
FOLDER_COLORS = {
    "갈색": "#ac725e",
    "연분홍": "#d06b64",
    "빨강": "#f83a22",
    "주홍": "#fa573c",
    "주황": "#ff7537",
    "밝은주황": "#ffad46",
    "노랑": "#fad165",
    "연노랑": "#fbe983",
    "연두": "#b3dc6c",
    "초록": "#7bd148",
    "진초록": "#16a765",
    "민트": "#42d692",
    "연민트": "#92e1c0",
    "하늘": "#9fe1e7",
    "연파랑": "#9fc6e7",
    "파랑": "#4986e7",
    "남보라": "#9a9cff",
    "연보라": "#b99aff",
    "보라": "#a47ae2",
    "자주": "#cd74e6",
    "분홍": "#f691b2",
    "흐린분홍": "#cca6ac",
    "회분홍": "#cabdbf",
    "회색": "#8f8f8f",
}


def _resolve_color(color: str) -> str:
    """한글 색 이름('노랑') 또는 팔레트 hex('#fad165')를 팔레트 hex로 바꿔준다."""
    if not color:
        return ""
    key = color.strip()
    if key in FOLDER_COLORS:
        return FOLDER_COLORS[key]
    low = key.lower()
    if not low.startswith("#"):
        low = "#" + low
    if low in FOLDER_COLORS.values():
        return low
    raise ValueError(
        f"'{color}'는 드라이브 폴더 팔레트에 없는 색입니다. "
        f"쓸 수 있는 이름: {', '.join(FOLDER_COLORS)}"
    )


def create_folder(
    name: str,
    parent_id: str = "root",
    color: str = "",
    starred: bool = False,
) -> dict:
    body = {
        "name": name,
        "mimeType": "application/vnd.google-apps.folder",
        "parents": [parent_id],
    }
    if color:
        body["folderColorRgb"] = _resolve_color(color)
    if starred:
        body["starred"] = True
    return (
        _drive().files()
        .create(
            body=body,
            fields="id,name,folderColorRgb,starred,webViewLink",
            supportsAllDrives=True,
        )
        .execute()
    )


def set_file_style(file_id: str, color: str = "", starred: bool | None = None) -> dict:
    """이미 있는 폴더·파일의 색상(폴더만)과 별표를 바꾼다."""
    body: dict = {}
    if color:
        body["folderColorRgb"] = _resolve_color(color)
    if starred is not None:
        body["starred"] = starred
    if not body:
        raise ValueError("color 또는 starred 중 하나는 지정해야 합니다.")
    return (
        _drive().files()
        .update(
            fileId=file_id,
            body=body,
            fields="id,name,folderColorRgb,starred,webViewLink",
            supportsAllDrives=True,
        )
        .execute()
    )


def move_file(file_id: str, new_parent_id: str) -> dict:
    file = (
        _drive().files()
        .get(fileId=file_id, fields="parents", supportsAllDrives=True)
        .execute()
    )
    old_parents = ",".join(file.get("parents", []))
    return (
        _drive().files()
        .update(
            fileId=file_id,
            addParents=new_parent_id,
            removeParents=old_parents,
            fields="id,name,parents",
            supportsAllDrives=True,
        )
        .execute()
    )


def delete_file(file_id: str) -> dict:
    _drive().files().delete(fileId=file_id, supportsAllDrives=True).execute()
    return {"status": "deleted", "file_id": file_id}
