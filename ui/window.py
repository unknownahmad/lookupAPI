# ==========================================
# MIDTERM CODE
# ==========================================

from functools import partial
import queue
import threading
import customtkinter as ctk

from functions.api_directory import get_api_details, get_api_directory, search_apis
from functions.database import save_API_result
from functions.logger import get_logger
from ui.menu import (
    ACCENT_HOVER, ACCENT_PRIMARY, ACCENT_SECONDARY, BG_CARD, BG_MAIN,
    BG_SURFACE, BORDER_COLOR, COLOR_ERROR, COLOR_SUCCESS, COLOR_WARNING,
    METHOD_COLORS, TEXT_MAIN, TEXT_MUTED, add_text_card,
    create_sidebar, show_activity_screen, show_home_screen,
    show_saved_apis_screen, wrap_long_text,
)

# ==========================================
# FINAL CODE
# ==========================================
from ui.test_apis_screen import show_test_apis_screen
from ui.theme import (
    BG_SURFACE_HOVER, BORDER_SUBTLE, BTN_HEIGHT, INPUT_HEIGHT, PAD_PAGE_X,
    RADIUS_BADGE, RADIUS_CONTROL, RADIUS_PANEL, TEXT_SECONDARY, font_mono,
    font_ui,
)

# ==========================================
# MIDTERM CODE
# ==========================================
MAX_VISIBLE_RESULTS = 75
MAX_VISIBLE_ENDPOINTS = 50
DISCOVER_POLL_INTERVAL_MS = 40


def clear_frame(frame):
    """Remove all child widgets from a container frame."""
    for child in frame.winfo_children():
        child.destroy()


def render_discover_details(details_frame, api, details):
    """Render structured, wrapped overview, links, and endpoints for a discovered API."""
    clear_frame(details_frame)
    if hasattr(details_frame, "_parent_canvas"):
        details_frame._parent_canvas.yview_moveto(0)

    details_frame.update_idletasks()
    panel_w = details_frame.winfo_width()
    avail_w = max(320, (panel_w if panel_w > 200 else 540) - 68)

    data = details if details is not None else api
    name = str(data.get("name") or api.get("name") or "Not available").strip() or "Not available"
    provider = str(api.get("provider") or data.get("provider") or "Not available").strip() or "Not available"
    version = str(data.get("version") or api.get("version") or "Not available").strip() or "Not available"
    doc_url = str(data.get("documentation_url") or api.get("documentation_url") or "").strip() or "Not available"
    base_url = str(data.get("base_url") or "").strip() or "Not available"
    description = str(data.get("description") or api.get("description") or "").strip() or "Not available"

    overview = ctk.CTkFrame(details_frame, fg_color=BG_CARD, corner_radius=RADIUS_CONTROL, border_width=1, border_color=BORDER_COLOR)
    overview.pack(padx=6, pady=(6, 4), fill="x")
    ctk.CTkLabel(overview, text="API OVERVIEW", text_color=ACCENT_SECONDARY, font=font_ui(10, "bold")).pack(padx=14, pady=(10, 2), anchor="w")
    ctk.CTkLabel(overview, text=wrap_long_text(name, max(24, avail_w // 10)), text_color=TEXT_MAIN, wraplength=avail_w, justify="left", anchor="w", font=font_ui(16, "bold")).pack(padx=14, pady=(0, 8), fill="x")

    meta_row = ctk.CTkFrame(overview, fg_color="transparent")
    meta_row.pack(padx=14, pady=(0, 12), fill="x")
    stack_meta = len(provider) + len(version) > 42
    for badge_text in [f"Provider: {provider}", f"Version: {version}"]:
        lbl = ctk.CTkLabel(meta_row, text=f"  {wrap_long_text(badge_text, max(28, avail_w // 8))}  ", fg_color=BG_SURFACE, text_color=TEXT_SECONDARY, corner_radius=RADIUS_BADGE, wraplength=avail_w - 12, justify="left", anchor="w", font=font_ui(11, "bold"))
        lbl.pack(pady=(0, 4), anchor="w") if stack_meta else lbl.pack(side="left", padx=(0, 8))

    add_text_card(details_frame, "DESCRIPTION", description, TEXT_MUTED, avail_w, wrap_mode="word", max_height=180)
    add_text_card(details_frame, "DOCUMENTATION", doc_url, ACCENT_SECONDARY, avail_w, wrap_mode="char", max_height=76, mono=True)
    add_text_card(details_frame, "BASE URL", base_url, ACCENT_PRIMARY, avail_w, wrap_mode="char", max_height=76, mono=True)

    ep_card = ctk.CTkFrame(details_frame, fg_color=BG_CARD, corner_radius=RADIUS_CONTROL, border_width=1, border_color=BORDER_COLOR)
    ep_card.pack(padx=6, pady=(4, 8), fill="x")
    endpoints = (details.get("endpoints") or []) if details is not None else []
    ctk.CTkLabel(ep_card, text=f"AVAILABLE ENDPOINTS ({len(endpoints)})", text_color=TEXT_MAIN, font=font_ui(11, "bold")).pack(padx=14, pady=(10, 6), anchor="w")

    if len(endpoints) == 0:
        msg = "Not available" if details is None else "No endpoints listed in this specification."
        ctk.CTkLabel(ep_card, text=msg, text_color=TEXT_MUTED, font=font_ui(12)).pack(padx=14, pady=(0, 10), anchor="w")
        return

    path_wrap_w = max(180, avail_w - 96)
    path_chars = max(24, int(path_wrap_w / 7.5))
    desc_wrap_w = max(240, avail_w - 36)
    desc_chars = max(32, int(desc_wrap_w / 7.0))

    for ep in endpoints[:MAX_VISIBLE_ENDPOINTS]:
        method = str(ep.get("method") or "GET").upper()
        path = str(ep.get("path") or "/")
        summary = str(ep.get("summary") or "Not available").strip() or "Not available"

        row = ctk.CTkFrame(ep_card, fg_color=BG_SURFACE, corner_radius=RADIUS_CONTROL)
        row.pack(padx=12, pady=3, fill="x")
        top = ctk.CTkFrame(row, fg_color="transparent")
        top.pack(padx=8, pady=(6, 2), fill="x")
        top.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(top, text=method, width=54, height=22, corner_radius=RADIUS_BADGE, anchor="center", fg_color=METHOD_COLORS.get(method, ACCENT_PRIMARY), text_color=TEXT_MAIN, font=font_ui(10, "bold")).grid(row=0, column=0, padx=(0, 8), sticky="nw")
        ctk.CTkLabel(top, text=wrap_long_text(path, path_chars), text_color=TEXT_MAIN, wraplength=path_wrap_w, justify="left", anchor="w", font=font_mono(11, "bold")).grid(row=0, column=1, sticky="ew")
        ctk.CTkLabel(row, text=wrap_long_text(summary, desc_chars), text_color=TEXT_MUTED, wraplength=desc_wrap_w, justify="left", anchor="w", font=font_ui(11)).pack(padx=10, pady=(2, 7), fill="x")

    if len(endpoints) > MAX_VISIBLE_ENDPOINTS:
        note = f"Showing first {MAX_VISIBLE_ENDPOINTS} of {len(endpoints)} endpoints."
        ctk.CTkLabel(ep_card, text=note, text_color=TEXT_MUTED, font=font_ui(11)).pack(padx=14, pady=(4, 10), anchor="w")


def _is_discover_view_active(state, widgets, session_id):
    """Return True only while the Discover screen for session_id is still mounted and active."""
    if state.get("discover_session_id") != session_id:
        return False
    if "active_section" in state and state["active_section"] != "discover":
        return False

    for key in ("status_label", "list_frame", "details_frame"):
        widget = widgets.get(key)
        if widget is None or not widget.winfo_exists():
            return False
    return True


def discover_directory_worker(result_queue):
    """Fetch the APIs.guru directory off the main thread and push the outcome to result_queue."""
    try:
        apis = get_api_directory()
        if not isinstance(apis, list):
            result_queue.put(
                {
                    "ok": False,
                    "apis": [],
                    "error": "Unexpected APIs.guru directory response format.",
                }
            )
            return
        result_queue.put({"ok": True, "apis": apis, "error": ""})
    except Exception as error:
        get_logger("lookupapi.ui.discover").error(
            "Directory worker failed (%s).", type(error).__name__
        )
        result_queue.put(
            {
                "ok": False,
                "apis": [],
                "error": "Could not load APIs.guru directory. Please try again.",
            }
        )


def apply_discover_directory_result(result, state, widgets):
    """Update Discover catalog state and widgets on the Tkinter main thread."""
    status_label = widgets["status_label"]
    count_label = widgets["count_label"]
    apis = result.get("apis") or []
    ok = bool(result.get("ok"))

    if not ok or len(apis) == 0:
        state["directory"] = []
        error_msg = (
            result.get("error")
            or "Could not load APIs.guru directory. Check your connection."
        )
        status_label.configure(text=error_msg, text_color=COLOR_ERROR)
        render_discover_list([], state, widgets)
        count_label.configure(text="Could not load directory")
        return

    state["directory"] = list(apis)
    status_label.configure(
        text="Catalog ready. Select an API to view specification details.",
        text_color=TEXT_MUTED,
    )
    query = widgets["search_entry"].get() if widgets.get("search_entry") else ""
    visible = (
        search_apis(query, state["directory"])
        if str(query or "").strip()
        else state["directory"]
    )
    render_discover_list(visible, state, widgets)


def poll_discover_directory(result_queue, req_id, session_id, state, widgets):
    """Poll the directory worker queue on the main Tkinter thread."""
    if not _is_discover_view_active(state, widgets, session_id):
        return
    if req_id != state.get("directory_request_id"):
        return

    try:
        result = result_queue.get_nowait()
    except queue.Empty:
        widgets["list_frame"].after(
            DISCOVER_POLL_INTERVAL_MS,
            partial(poll_discover_directory, result_queue, req_id, session_id, state, widgets),
        )
        return

    apply_discover_directory_result(result, state, widgets)


def discover_details_worker(api, result_queue):
    """Fetch and parse OpenAPI specification details off the main thread."""
    try:
        details = get_api_details(dict(api))
        result_queue.put({"ok": True, "details": details, "error": ""})
    except Exception as error:
        get_logger("lookupapi.ui.discover").error(
            "Specification worker failed (%s).", type(error).__name__
        )
        result_queue.put(
            {
                "ok": False,
                "details": None,
                "error": "Failed to load specification details",
            }
        )


def apply_discover_details_result(api, result, state, widgets):
    """Update selected API state and details panel on the Tkinter main thread."""
    details_frame = widgets["details_frame"]
    status_label = widgets["status_label"]
    details = result.get("details") if result.get("ok") else None

    if details is not None:
        selected = dict(api)
        selected.update(details)
        state["selected_api"] = selected
        status_label.configure(
            text=f"Loaded '{str(selected.get('name') or '')[:45]}' ({len(details.get('endpoints', []))} endpoints).",
            text_color=COLOR_SUCCESS,
        )
    else:
        state["selected_api"] = dict(api)
        if not result.get("ok") and result.get("error"):
            warn_msg = f"Loaded basic info ({result['error']})."
        else:
            warn_msg = "Loaded basic info (full specification unavailable)."
        status_label.configure(text=warn_msg, text_color=COLOR_WARNING)

    render_discover_details(details_frame, api, details)


def poll_discover_details(result_queue, req_id, session_id, api, state, widgets):
    """Poll the specification worker queue on the main Tkinter thread."""
    if not _is_discover_view_active(state, widgets, session_id):
        return
    if req_id != state.get("details_request_id"):
        return

    try:
        result = result_queue.get_nowait()
    except queue.Empty:
        widgets["details_frame"].after(
            DISCOVER_POLL_INTERVAL_MS,
            partial(poll_discover_details, result_queue, req_id, session_id, api, state, widgets),
        )
        return

    apply_discover_details_result(api, result, state, widgets)


def select_discover_api(api, state, widgets):
    """Start background specification loading for the chosen API and show a loading state."""
    details_frame = widgets["details_frame"]
    status_label = widgets["status_label"]

    req_id = state.get("details_request_id", 0) + 1
    state["details_request_id"] = req_id
    session_id = state.get("discover_session_id", 0)
    state["selected_api"] = None

    status_label.configure(
        text=f"Loading specification for '{str(api.get('name') or '')[:45]}'...",
        text_color=ACCENT_SECONDARY,
    )
    clear_frame(details_frame)
    ctk.CTkLabel(
        details_frame,
        text="Loading OpenAPI specification and endpoints, please wait...",
        text_color=TEXT_MUTED,
        font=font_ui(12),
    ).pack(padx=14, pady=18, anchor="w")

    result_queue = queue.Queue()
    worker = threading.Thread(
        target=discover_details_worker,
        args=(dict(api), result_queue),
        daemon=True,
    )
    worker.start()
    details_frame.after(
        DISCOVER_POLL_INTERVAL_MS,
        partial(poll_discover_details, result_queue, req_id, session_id, dict(api), state, widgets),
    )


def render_discover_list(apis, state, widgets):
    """Populate the scrollable catalog list with matching API buttons."""
    list_frame = widgets["list_frame"]
    count_label = widgets["count_label"]

    clear_frame(list_frame)
    total = len(apis)
    visible = apis[:MAX_VISIBLE_RESULTS]

    if total == 0:
        count_label.configure(text="0 APIs found")
        ctk.CTkLabel(list_frame, text="No matching APIs found.", text_color=TEXT_MUTED, font=font_ui(12)).pack(padx=10, pady=14, anchor="w")
        return

    if total > MAX_VISIBLE_RESULTS:
        count_label.configure(text=f"{total} APIs available (showing top {MAX_VISIBLE_RESULTS} — type to filter)")
    else:
        count_label.configure(text=f"Showing {total} matching APIs")

    for api in visible:
        raw_name = str(api.get("name") or "Not available")
        raw_prov = str(api.get("provider") or "Not available")
        name_txt = raw_name if len(raw_name) <= 34 else raw_name[:31] + "..."
        prov_txt = raw_prov if len(raw_prov) <= 30 else raw_prov[:27] + "..."
        ctk.CTkButton(
            list_frame, text=f"{name_txt}\n{prov_txt}",
            command=partial(select_discover_api, api, state, widgets),
            height=44, corner_radius=RADIUS_CONTROL, anchor="w", fg_color=BG_SURFACE,
            hover_color=BG_SURFACE_HOVER, text_color=TEXT_MAIN, font=font_ui(12),
        ).pack(padx=4, pady=3, fill="x")


def handle_discover_search(state, widgets, _event=None):
    """Filter the loaded API catalog using the current search input."""
    query = widgets["search_entry"].get()
    results = search_apis(query, state["directory"])
    render_discover_list(results, state, widgets)


def handle_save_api(state, widgets):
    """Save the selected API and display success, duplicate, config, or DB error feedback."""
    selected = state.get("selected_api")
    status_label = widgets["status_label"]

    if not selected:
        status_label.configure(text="Please select an API from the list before saving.", text_color=COLOR_WARNING)
        return

    result = save_API_result(selected)
    status = result.get("status")
    if status == "success":
        status_label.configure(text="API saved successfully", text_color=COLOR_SUCCESS)
    elif status == "duplicate":
        status_label.configure(text="This API is already saved", text_color=COLOR_WARNING)
    elif status == "invalid":
        status_label.configure(
            text=result.get("error") or "Invalid API data. Cannot save.",
            text_color=COLOR_WARNING,
        )
    elif status == "config_error":
        status_label.configure(
            text=result.get("error") or "Database configuration is missing or invalid.",
            text_color=COLOR_ERROR,
        )
    else:
        status_label.configure(
            text=result.get("error") or "Database unavailable. Could not save API.",
            text_color=COLOR_ERROR,
        )


def show_discover_screen(content_frame, state, on_back):
    """Build and display the Discover APIs catalog and details screen."""
    state["selected_api"] = None
    state["active_section"] = "discover"
    session_id = state.get("discover_session_id", 0) + 1
    state["discover_session_id"] = session_id

    header = ctk.CTkFrame(content_frame, fg_color="transparent")
    header.pack(padx=PAD_PAGE_X, pady=(18, 8), fill="x")
    title_col = ctk.CTkFrame(header, fg_color="transparent")
    title_col.pack(side="left", fill="x", expand=True)
    ctk.CTkLabel(title_col, text="Discover APIs", font=font_ui(20, "bold"), text_color=TEXT_MAIN).pack(anchor="w")
    ctk.CTkLabel(title_col, text="Search public OpenAPI specifications from the APIs.guru directory", font=font_ui(12), text_color=TEXT_MUTED).pack(anchor="w")
    ctk.CTkButton(header, text="← Back to Home", command=on_back, width=118, height=BTN_HEIGHT, corner_radius=RADIUS_CONTROL, fg_color=BG_CARD, hover_color=BG_SURFACE, border_width=1, border_color=BORDER_COLOR, text_color=TEXT_MUTED, font=font_ui(12)).pack(side="right", anchor="n")

    search_row = ctk.CTkFrame(content_frame, fg_color="transparent")
    search_row.pack(padx=PAD_PAGE_X, pady=(0, 10), fill="x")
    search_entry = ctk.CTkEntry(search_row, height=INPUT_HEIGHT, corner_radius=RADIUS_CONTROL, fg_color=BG_CARD, border_color=BORDER_COLOR, text_color=TEXT_MAIN, placeholder_text_color=TEXT_MUTED, font=font_ui(13), placeholder_text="Filter catalog by API name or provider (e.g. GitHub, NASA, Stripe)...")
    search_entry.pack(side="left", padx=(0, 8), fill="x", expand=True)

    body = ctk.CTkFrame(content_frame, fg_color="transparent")
    body.pack(padx=PAD_PAGE_X, pady=(0, 18), fill="both", expand=True)
    body.grid_columnconfigure(0, weight=1, uniform="split")
    body.grid_columnconfigure(1, weight=2, uniform="split")
    body.grid_rowconfigure(0, weight=1)

    left_panel = ctk.CTkFrame(body, fg_color=BG_CARD, corner_radius=RADIUS_PANEL, border_width=1, border_color=BORDER_COLOR)
    left_panel.grid(row=0, column=0, padx=(0, 8), sticky="nsew")
    count_label = ctk.CTkLabel(left_panel, text="Loading API directory...", font=font_ui(11, "bold"), text_color=TEXT_MUTED)
    count_label.pack(padx=12, pady=(10, 4), anchor="w")
    list_frame = ctk.CTkScrollableFrame(left_panel, fg_color=BG_MAIN, corner_radius=RADIUS_CONTROL)
    list_frame.pack(padx=10, pady=(0, 10), fill="both", expand=True)

    right_panel = ctk.CTkFrame(body, fg_color=BG_CARD, corner_radius=RADIUS_PANEL, border_width=1, border_color=BORDER_COLOR)
    right_panel.grid(row=0, column=1, padx=(8, 0), sticky="nsew")
    details_frame = ctk.CTkScrollableFrame(right_panel, fg_color=BG_MAIN, corner_radius=RADIUS_CONTROL, border_width=1, border_color=BORDER_COLOR)
    details_frame.pack(padx=14, pady=(14, 8), fill="both", expand=True)
    ctk.CTkLabel(details_frame, text="Select an API from the catalog on the left to inspect its overview, documentation, base URL, and endpoints.", text_color=TEXT_MUTED, wraplength=420, justify="left", font=font_ui(12)).pack(padx=14, pady=18, anchor="w")

    ctk.CTkFrame(right_panel, height=1, fg_color=BORDER_SUBTLE).pack(padx=14, pady=(2, 8), fill="x")
    footer = ctk.CTkFrame(right_panel, fg_color="transparent")
    footer.pack(padx=14, pady=(0, 14), fill="x")
    status_label = ctk.CTkLabel(footer, text="", font=font_ui(12), text_color=TEXT_MUTED, anchor="w")

    widgets = {"search_entry": search_entry, "count_label": count_label, "list_frame": list_frame, "details_frame": details_frame, "status_label": status_label}
    ctk.CTkButton(search_row, text="Search", command=partial(handle_discover_search, state, widgets), width=92, height=INPUT_HEIGHT, corner_radius=RADIUS_CONTROL, fg_color=ACCENT_PRIMARY, hover_color=ACCENT_HOVER, font=font_ui(12, "bold")).pack(side="left")
    search_entry.bind("<KeyRelease>", partial(handle_discover_search, state, widgets))
    ctk.CTkButton(footer, text="Save API", command=partial(handle_save_api, state, widgets), width=106, height=BTN_HEIGHT, corner_radius=RADIUS_CONTROL, fg_color=ACCENT_PRIMARY, hover_color=ACCENT_HOVER, font=font_ui(12, "bold")).pack(side="left", padx=(0, 12))
    status_label.pack(side="left", fill="x", expand=True)

    if len(state["directory"]) > 0:
        status_label.configure(
            text="Catalog ready. Select an API to view specification details.",
            text_color=TEXT_MUTED,
        )
        render_discover_list(state["directory"], state, widgets)
        return

    count_label.configure(text="Loading API directory...")
    ctk.CTkLabel(
        list_frame,
        text="Loading API catalog from APIs.guru, please wait...",
        text_color=TEXT_MUTED,
        font=font_ui(12),
    ).pack(padx=10, pady=14, anchor="w")
    status_label.configure(
        text="Loading API directory from APIs.guru...",
        text_color=ACCENT_SECONDARY,
    )

    req_id = state.get("directory_request_id", 0) + 1
    state["directory_request_id"] = req_id
    result_queue = queue.Queue()
    worker = threading.Thread(
        target=discover_directory_worker,
        args=(result_queue,),
        daemon=True,
    )
    worker.start()
    list_frame.after(
        DISCOVER_POLL_INTERVAL_MS,
        partial(poll_discover_directory, result_queue, req_id, session_id, state, widgets),
    )


def navigate_to(section, content_frame, state, callbacks):
    """Switch the main content area to the selected section and update sidebar state."""
    state["active_section"] = section
    state["discover_session_id"] = state.get("discover_session_id", 0) + 1
    clear_frame(content_frame)
    for nav_key, btn in state.get("nav_buttons", {}).items():
        if nav_key == section:
            btn.configure(fg_color=BG_SURFACE, text_color=TEXT_MAIN, border_width=1, border_color=ACCENT_PRIMARY, font=font_ui(13, "bold"))
        else:
            btn.configure(fg_color="transparent", text_color=TEXT_MUTED, border_width=0, font=font_ui(13))

    if section == "home":
        show_home_screen(content_frame, callbacks)
    elif section == "discover":
        show_discover_screen(content_frame, state, callbacks["home"])
    elif section == "saved":
        show_saved_apis_screen(content_frame, callbacks["home"])
    elif section == "activity":
        show_activity_screen(content_frame, callbacks["home"])
    # ==========================================
    # FINAL CODE
    # ==========================================
    elif section == "test_apis":
        show_test_apis_screen(content_frame, callbacks["home"])

# ==========================================
# MIDTERM CODE
# ==========================================
def start_application(auto_mainloop=True):
    """Initialize the main LOOKUPAPI window and start the GUI event loop."""
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")

    window = ctk.CTk()
    window.title("LOOKUPAPI — API Explorer & Tester")
    window.geometry("1160x720")
    window.minsize(980, 620)
    window.configure(fg_color=BG_MAIN)

    state = {
        "directory": [],
        "selected_api": None,
        "nav_buttons": {},
        "active_section": "home",
        "discover_session_id": 0,
        "directory_request_id": 0,
        "details_request_id": 0,
    }
    content_frame = ctk.CTkFrame(window, corner_radius=0, fg_color=BG_MAIN)

    callbacks = {}
    callbacks["home"] = partial(navigate_to, "home", content_frame, state, callbacks)
    callbacks["discover"] = partial(navigate_to, "discover", content_frame, state, callbacks)
    callbacks["saved"] = partial(navigate_to, "saved", content_frame, state, callbacks)
    callbacks["activity"] = partial(navigate_to, "activity", content_frame, state, callbacks)
    # ==========================================
    # FINAL CODE
    # ==========================================
    callbacks["test_apis"] = partial(navigate_to, "test_apis", content_frame, state, callbacks)
    # ==========================================
    # MIDTERM CODE
    # ==========================================
    callbacks["exit"] = window.destroy

    state["nav_buttons"] = create_sidebar(window, callbacks)
    content_frame.pack(side="right", fill="both", expand=True)
    window.lookup_state = state
    window.lookup_callbacks = callbacks
    window.lookup_content = content_frame

    navigate_to("home", content_frame, state, callbacks)
    if auto_mainloop:
        window.mainloop()
    return window
