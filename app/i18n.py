"""Small message catalog for backend-facing strings (English / Japanese).

The UI sends its current language via the ``Accept-Language`` header. Background
workers remember the language of the request that started them through
``tasks`` so that progress messages stay consistent.
"""
from __future__ import annotations

DEFAULT_LANG = "en"
LANGS = ("en", "ja")

MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        "err.hf_download_active": "This model is already being downloaded",
        "err.hf_download_done": "This model is already downloaded (delete it first to download again)",
        "err.not_found": "Not found",
        # generic
        "task.preparing": "Preparing...",
        "task.done": "Done",
        "task.failed": "Failed",
        "task.cancelled": "Cancelled",
        "task.downloading": "Downloading...",
        "task.hf_downloading": "Downloading {repo}...",
        "task.done_name": "Done: {name}",
        "task.extracting": "Extracting...",
        "task.finalizing": "Almost done — writing files to disk...",
        "task.verifying": "Verifying SHA256...",
        "task.update_title": "Update: v{version}",
        "task.update_downloading": "Downloading the update...",
        "task.update_ready": "Update downloaded. Restarting to apply...",
        "task.hf_download": "HF: {repo}",
        "task.url_download": "URL: {url}",
        # chats
        "chat.new_title": "New chat",
        "chat.untitled": "Untitled",
        # errors
        "err.bad_repo_id": "repo_id must be in 'org/name' format",
        "err.bad_url": "URL must start with http:// or https://",
        "err.search_query_required": "Enter a search query",
        "err.search_failed": "Model search failed: {error}",
        "err.search_unreachable": "Could not reach Hugging Face ({error}). Check your network, proxy or firewall — the connection timed out or was reset.",
        "err.update_failed": "Update check failed: {error}",
        "err.update_no_asset": "This release has no downloadable update asset",
        "err.update_checksums": "Update verification failed (no checksums in the release)",
        "err.update_not_available": "No update to apply. Check again first.",
        "err.update_source_mode": "In-app updates are only available for the packaged app. "
                                  "From source, update with git pull.",
        "err.update_managed_mode": "This installation is managed by the system package "
                                   "manager. Install the new .deb package to update.",
        "err.model_not_found": "Model not found",
        "err.model_not_found_id": "Model '{name}' not found",
        "err.no_model_selected": "No model selected",
        "err.genai_not_loaded": "No model is loaded. Load a model first (engine: GenAI).",
        "err.genai_diffusion_not_loaded": "No image model is loaded. Load a diffusion model first (engine: GenAI).",
        "err.genai_chat_on_image_model": "An image model is loaded; chat is unavailable. Unload it to chat first.",
        "err.prompt_required": "prompt is required",
        "err.genai_mode_unsupported": "mode {mode} is not supported by the GenAI engine",
        "err.genai_path_unsupported": "This endpoint is not served by the GenAI engine (chat completions only)",
        "err.bad_mode": "mode must be one of: {allowed}",
        "err.bad_option_value": "{key} must be one of: {allowed} (empty = model default)",
        "err.bad_option_number": "{key} must be a number",
        "err.bad_port": "{key} must be an integer between 1 and 65535",
        "err.bad_chat_id": "Invalid chat id",
        "err.chat_not_found": "Chat not found",
        "err.bad_chat_import": "Not a chat-history export file",
        "err.cancelled": "Cancelled",
        "err.sha_mismatch": "SHA256 mismatch (the download may be corrupted)",
        "err.unsafe_archive": "Archive contains an unsafe path",
        "err.delete_failed": "Failed to delete {path} (it may be in use by another process)",
        # runtime log lines
    },
    "ja": {
        "err.hf_download_active": "このモデルはすでにダウンロード中です",
        "err.hf_download_done": "このモデルはすでにダウンロード済みです（再取得するには先に削除してください）",
        "err.not_found": "見つかりません",
        # generic
        "task.preparing": "準備中...",
        "task.done": "完了",
        "task.failed": "失敗",
        "task.cancelled": "キャンセルしました",
        "task.downloading": "ダウンロード中...",
        "task.hf_downloading": "{repo} をダウンロード中...",
        "task.done_name": "完了: {name}",
        "task.extracting": "展開中...",
        "task.finalizing": "もうすぐ完了 — ファイルを書き込み中...",
        "task.verifying": "SHA256 検証中...",
        "task.update_title": "アップデート: v{version}",
        "task.update_downloading": "アップデートをダウンロード中...",
        "task.update_ready": "更新をダウンロードしました。再起動して適用します...",
        "task.hf_download": "HF: {repo}",
        "task.url_download": "URL: {url}",
        # chats
        "chat.new_title": "新しいチャット",
        "chat.untitled": "無題",
        # errors
        "err.bad_repo_id": "repo_id を 'org/name' 形式で指定してください",
        "err.bad_url": "http(s) のURLを指定してください",
        "err.search_query_required": "検索キーワードを入力してください",
        "err.search_failed": "モデル検索に失敗しました: {error}",
        "err.search_unreachable": "Hugging Faceに接続できません（{error}）。ネットワーク・プロキシ・ファイアウォールを確認してください",
        "err.update_failed": "更新の確認に失敗しました: {error}",
        "err.update_no_asset": "このリリースには更新用ファイルがありません",
        "err.update_checksums": "更新の検証に失敗しました（リリースにチェックサムがありません）",
        "err.update_not_available": "適用できる更新がありません。先に更新を確認してください。",
        "err.update_source_mode": "アプリ内更新はパッケージ版専用です。ソース実行では git pull で更新してください。",
        "err.update_managed_mode": "このインストールはシステムのパッケージ管理下にあります。新しい .deb パッケージをインストールして更新してください。",
        "err.model_not_found": "モデルが見つかりません",
        "err.model_not_found_id": "モデル '{name}' が見つかりません",
        "err.no_model_selected": "モデルが選択されていません",
        "err.genai_not_loaded": "モデルがロードされていません。先にロードしてください（エンジン: GenAI）",
        "err.genai_diffusion_not_loaded": "画像モデルがロードされていません。先に拡散モデルをロードしてください（エンジン: GenAI）",
        "err.genai_chat_on_image_model": "画像モデルがロード中です。チャットには先にアンロードしてください",
        "err.prompt_required": "プロンプトを指定してください",
        "err.genai_mode_unsupported": "モード {mode} は GenAI エンジンでは対応していません",
        "err.genai_path_unsupported": "このエンドポイントは GenAI エンジンでは提供されません（チャット補完のみ対応）",
        "err.bad_mode": "mode は {allowed} のいずれかです",
        "err.bad_option_value": "{key} は {allowed} のいずれかです（空欄=モデル既定）",
        "err.bad_option_number": "{key} は数値で指定してください",
        "err.bad_port": "{key} は 1〜65535 の整数で指定してください",
        "err.bad_chat_id": "不正なIDです",
        "err.chat_not_found": "チャットが見つかりません",
        "err.bad_chat_import": "チャット履歴のエクスポートファイルではありません",
        "err.cancelled": "キャンセルされました",
        "err.sha_mismatch": "SHA256 が一致しません（ダウンロード破損の可能性）",
        "err.unsafe_archive": "アーカイブに安全でないパスが含まれています",
        "err.delete_failed": "削除に失敗しました（他のプロセスが使用中かもしれません）: {path}",
        # runtime log lines
    },
}


def normalize(lang: str | None) -> str:
    """Map an Accept-Language-ish value to a supported language code."""
    if lang and lang.strip().lower().startswith("ja"):
        return "ja"
    return DEFAULT_LANG


def tr(lang: str | None, msg_key: str, **fmt) -> str:
    """Translate ``msg_key`` into ``lang``, falling back to English, then the key."""
    table = MESSAGES.get(normalize(lang), MESSAGES[DEFAULT_LANG])
    template = table.get(msg_key) or MESSAGES[DEFAULT_LANG].get(msg_key) or msg_key
    try:
        return template.format(**fmt)
    except (KeyError, IndexError, ValueError):
        return template
