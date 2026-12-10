import streamlit as st
from openai import OpenAI, BadRequestError, NotFoundError, PermissionDeniedError
import base64
import re
from pathlib import Path

# ============ АВТОРИЗАЦИЯ ============
# Вставь свой ключ вместо ТВОЙ_КЛЮЧ_ЗДЕСЬ, не удаляя кавычки
try:
    client = OpenAI()
except Exception as _init_err:
    # В лог — только тип ошибки (без текста: в нём могут оказаться технические детали)
    print(f"[Neural Codex error] client-init: type={type(_init_err).__name__}")
    client = None
# ============ НАСТРОЙКА СТРАНИЦЫ ============
st.set_page_config(
    page_title="Neural Codex — Wisdom Distilled",
    page_icon="📖",
    layout="centered",
    initial_sidebar_state="collapsed"
)
if client is None:
    st.error("Neural Codex is temporarily unavailable. Please try again later.")
    st.stop()

# ============ ЗАГРУЗЧИК ИЗОБРАЖЕНИЙ (Base64) ============
def load_bg_image(name):
    """Ищет файл картинки в папке и кодирует его в текстовый формат Base64"""
    for ext in ["jpg", "jpeg", "png", "webp"]:
        path = Path(f"{name}.{ext}")
        if path.exists():
            with open(path, "rb") as f:
                data = base64.b64encode(f.read()).decode()
            return f"data:image/{ext};base64,{data}"
    return None

# ============ ИНИЦИАЛИЗАЦИЯ ПАМЯТИ (Session State) ============
if "stage" not in st.session_state:
    st.session_state.stage = "input"
if "messages" not in st.session_state:
    st.session_state.messages = []
if "initial_report" not in st.session_state:
    st.session_state.initial_report = ""
if "user_situation" not in st.session_state:
    st.session_state.user_situation = ""
if "user_category" not in st.session_state:
    st.session_state.user_category = ""
# --- память для режима "Understand a book" ---
if "book_stage" not in st.session_state:
    st.session_state.book_stage = "input"
if "book_summary" not in st.session_state:
    st.session_state.book_summary = ""
if "book_title_saved" not in st.session_state:
    st.session_state.book_title_saved = ""
if "book_author_saved" not in st.session_state:
    st.session_state.book_author_saved = ""
if "book_depth_saved" not in st.session_state:
    st.session_state.book_depth_saved = ""
# --- память для шага уточняющих вопросов (Adaptive Diagnosis) ---
if "clarify_questions" not in st.session_state:
    st.session_state.clarify_questions = []
# clarify_used — только пары вопрос/ответ, реально вошедшие в успешный отчёт (их показываем и экспортируем)
if "clarify_used" not in st.session_state:
    st.session_state.clarify_used = []
# clarify_drafts — черновики ответов, чтобы не терялись при переключении режимов или сбое
if "clarify_drafts" not in st.session_state:
    st.session_state.clarify_drafts = ["", "", ""]
# --- черновик текста ситуации: не теряется при смене категории и при возврате "Edit my situation" ---
if "situation_draft" not in st.session_state:
    st.session_state.situation_draft = ""

# ============ КАРТА СООТВЕТСТВИЯ: КАТЕГОРИЯ ➡️ ФОН И АКЦЕНТ ============
CATEGORY_BACKGROUNDS = {
    "Select your focus area...": {"image": "bg_default", "accent": "#d4af37"},
    "Business, Scaling & Finance": {"image": "bg_business", "accent": "#fbbf24"},
    "Relationships & Communication": {"image": "bg_relationships", "accent": "#f9a8d4"},
    "Energy, Health & Biohacking": {"image": "bg_health", "accent": "#86efac"},
    "Search for Meaning, Philosophy & Strategy": {"image": "bg_philosophy", "accent": "#fbbf24"}
}

# ============ КАРТА СООТВЕТСТВИЯ: КАТЕГОРИЯ ➡️ ПРИМЕР-ПОДСКАЗКА ============
# Текст-пример в поле Step 2 меняется в зависимости от выбранной категории
CATEGORY_PLACEHOLDERS = {
    "Select your focus area...": "Example: Describe what you're facing right now — the more honest and specific you are, the more precise the guidance will be...",
    "Business, Scaling & Finance": "Example: I manage several business entities, time is tight, and I want to optimize processes to scale...",
    "Relationships & Communication": "Example: I keep having the same painful argument with someone close to me, and I don't know how to break the pattern...",
    "Energy, Health & Biohacking": "Example: My energy crashes every afternoon, my sleep is inconsistent, and I can't stick to any routine for long...",
    "Search for Meaning, Philosophy & Strategy": "Example: I've reached my goals but feel a quiet emptiness, and I'm questioning what I'm really working toward..."
}

# Определяем, какую категорию выбрал пользователь в выпадающем списке
current_category = st.session_state.get("selected_category", "Select your focus area...")
# После ухода с экрана ввода Streamlit забывает значение выпадающего списка — берём сохранённую категорию,
# чтобы фон и акцент категории оставались на экранах вопросов и отчёта (только в режиме "Books for my situation")
if (
    current_category == "Select your focus area..."
    and st.session_state.stage in ("clarify", "chat")
    and st.session_state.user_category
    and st.session_state.get("app_mode", "📚 Books for my situation") == "📚 Books for my situation"
):
    current_category = st.session_state.user_category
bg_info = CATEGORY_BACKGROUNDS.get(current_category, CATEGORY_BACKGROUNDS["Select your focus area..."])
bg_image = load_bg_image(bg_info["image"])
accent_color = bg_info["accent"]

# Если конкретная картинка не найдена в папке, подставляем главную по умолчанию
if not bg_image:
    bg_image = load_bg_image("bg_default")

# ============ ФОРМИРОВАНИЕ СТИЛЯ CSS ============
bg_style = ""
if bg_image:
    # linear-gradient накладывает темную полупрозрачную пленку поверх фотографии (75% и 85% темноты)
    bg_style = f"""
        background-image: 
            linear-gradient(rgba(10, 14, 39, 0.75), rgba(10, 14, 39, 0.85)),
            url('{bg_image}');
        background-size: cover;
        background-position: center;
        background-attachment: fixed;
        background-repeat: no-repeat;
    """
else:
    # Если картинок вообще нет в папке, включится этот запасной красивый градиент
    bg_style = "background: linear-gradient(135deg, #0a0e27 0%, #1a1f4e 50%, #2d1b69 100%);"

# Внедрение кастомного премиум-дизайна
st.markdown(f"""
<style>
    /* Динамический фон всего приложения с плавной сменой за 1.2 секунды */
    .stApp {{
        {bg_style}
        transition: background-image 1.2s ease-in-out;
    }}
    
    /* Шрифты и тени для текста */
    html, body, [class*="css"] {{
        font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
    }}
    
    h1, h2, h3, h4 {{
        color: #ffffff !important;
        font-weight: 700 !important;
        letter-spacing: -0.02em;
        text-shadow: 0 2px 20px rgba(0,0,0,0.5);
    }}
    
    h1 {{
        font-size: 4rem !important;
        text-align: center;
        background: linear-gradient(135deg, #ffffff 0%, {accent_color} 100%);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        background-clip: text;
        margin-bottom: 0 !important;
        text-shadow: none;
    }}
    
    .hook {{
        color: #ffffff !important;
        font-size: 2.4rem !important;
        font-weight: 700 !important;
        line-height: 1.2 !important;
        text-align: center;
        margin-top: 12px !important;
        margin-bottom: 6px !important;
        text-shadow: 0 2px 15px rgba(0,0,0,0.7);
    }}
    
    .tagline {{
        color: rgba(255,255,255,0.85) !important;
        font-size: 1.2rem;
        font-weight: 300;
        font-style: italic;
        text-align: center;
        margin-top: 10px;
        text-shadow: 0 2px 15px rgba(0,0,0,0.7);
    }}
    
    p, label, .stMarkdown {{
        color: rgba(255,255,255,0.95) !important;
        text-shadow: 0 1px 8px rgba(0,0,0,0.4);
    }}
    
    /* Настройка полей ввода под "Матовое стекло" */
    .stSelectbox > div > div, .stTextArea > div > div > textarea {{
        background: rgba(0, 0, 0, 0.4) !important;
        border: 1px solid rgba(255,255,255,0.25) !important;
        border-radius: 12px !important;
        color: white !important;
        backdrop-filter: blur(15px);
        -webkit-backdrop-filter: blur(15px);
    }}
    
    .stTextArea > div > div > textarea:focus, .stSelectbox > div > div:focus-within {{
        border-color: {accent_color} !important;
        box-shadow: 0 0 0 3px {accent_color}40 !important;
    }}
    
    .stTextArea textarea::placeholder {{
        color: #6b7280 !important;
        -webkit-text-fill-color: #6b7280 !important;
        opacity: 1 !important;
    }}

    /* Выбранная категория: белый текст на тёмном поле (раньше был тёмный на тёмном — не видно выбора) */
    .stSelectbox input {{
        color: #ffffff !important;
        -webkit-text-fill-color: #ffffff !important;
        caret-color: #ffffff !important;
        font-weight: 600 !important;
        opacity: 1 !important;
    }}
    .stSelectbox input::placeholder {{
        color: rgba(255,255,255,0.75) !important;
        -webkit-text-fill-color: rgba(255,255,255,0.75) !important;
    }}
    .stSelectbox svg {{
        fill: #ffffff !important;
        color: #ffffff !important;
    }}
    /* Старые версии Streamlit показывают выбранное значение не в <input>, а в обычном блоке */
    .stSelectbox [data-baseweb="select"] div {{
        color: #ffffff !important;
    }}

    /* Переключатели (режим сайта и глубина разбора) — крупные «таблетки» вместо мелких точек */
    [data-testid="stRadio"] [role="radiogroup"] {{
        gap: 10px !important;
        flex-wrap: wrap !important;
    }}
    [data-testid="stRadio"] [role="radiogroup"] label {{
        background: rgba(0, 0, 0, 0.35) !important;
        border: 1.5px solid rgba(255,255,255,0.28) !important;
        border-radius: 999px !important;
        padding: 9px 18px !important;
        margin: 0 !important;
        cursor: pointer !important;
        transition: all 0.2s ease !important;
    }}
    [data-testid="stRadio"] [role="radiogroup"] label:hover {{
        border-color: {accent_color} !important;
    }}
    [data-testid="stRadio"] [role="radiogroup"] label p {{
        font-size: 1rem !important;
        font-weight: 600 !important;
    }}
    /* Глубина разбора: крупный ползунок в заметной рамке, под ним — все четыре уровня */
    .st-key-depth_card {{
        background: rgba(0, 0, 0, 0.38) !important;
        border: 1.5px solid rgba(255,255,255,0.25) !important;
        border-radius: 16px !important;
        padding: 20px 26px 14px 26px !important;
        backdrop-filter: blur(12px);
        -webkit-backdrop-filter: blur(12px);
    }}
    .st-key-depth_card [data-testid="stSlider"] [data-testid="stWidgetLabel"] p {{
        font-size: 1.2rem !important;
        font-weight: 700 !important;
    }}
    /* сам ползунок (линия, бегунок, подпись над бегунком) увеличиваем целиком */
    .st-key-depth_card [data-testid="stSlider"] [role="group"] {{
        zoom: 1.5;
        margin-top: 6px;
    }}
    .st-key-depth_card [data-testid="stSliderThumbValue"] p {{
        color: {accent_color} !important;
        font-weight: 700 !important;
    }}
    /* стандартные подписи только по краям прячем — ниже показываем все четыре уровня */
    .st-key-depth_card [data-testid="stSliderTickBar"] {{
        display: none !important;
    }}
    .depth-levels {{
        position: relative;
        height: 1.7rem;
        margin: -18px 4px 2px 4px;
    }}
    .depth-levels span {{
        position: absolute;
        top: 0;
        white-space: nowrap;
        font-size: 0.95rem;
        font-weight: 600;
        color: rgba(255,255,255,0.55);
    }}
    .depth-levels span.on {{
        color: {accent_color};
        font-weight: 800;
    }}
    [data-testid="stRadio"] [role="radiogroup"] label[data-selected="true"],
    [data-testid="stRadio"] [role="radiogroup"] label:has(input:checked) {{
        background: {accent_color}2e !important;
        border-color: {accent_color} !important;
        box-shadow: 0 0 0 2px {accent_color}55, 0 0 18px {accent_color}35 !important;
    }}
    
    /* Кнопки с неоновым свечением в цвет выбранной категории */
    .stButton > button {{
        background: linear-gradient(135deg, {accent_color} 0%, {accent_color}dd 100%) !important;
        color: #0a0e27 !important;
        border: none !important;
        border-radius: 12px !important;
        padding: 14px 28px !important;
        font-weight: 700 !important;
        font-size: 1rem !important;
        letter-spacing: 0.3px;
        transition: all 0.3s ease !important;
        box-shadow: 0 8px 25px rgba(0,0,0,0.4), 0 0 30px {accent_color}30 !important;
    }}
    
    .stButton > button:hover {{
        transform: translateY(-2px) !important;
        box-shadow: 0 12px 35px rgba(0,0,0,0.5), 0 0 40px {accent_color}50 !important;
        filter: brightness(1.1);
    }}
    
    .stDownloadButton > button {{
        background: rgba(255,255,255,0.15) !important;
        color: white !important;
        border: 1px solid rgba(255,255,255,0.3) !important;
        backdrop-filter: blur(10px);
    }}
    
    .stSubheader, h2, h3 {{
        color: white !important;
        margin-top: 30px !important;
    }}
    
    hr {{
        border-color: rgba(255,255,255,0.2) !important;
        margin: 30px 0 !important;
    }}
    
    .stSuccess, .stWarning, .stError, .stInfo {{
        background: rgba(0,0,0,0.5) !important;
        backdrop-filter: blur(15px);
        border-radius: 12px !important;
        border-left: 4px solid {accent_color} !important;
        color: white !important;
    }}
    
    /* Карточки чата с эффектом Glassmorphism */
    .stChatMessage {{
        background: rgba(0,0,0,0.5) !important;
        border-radius: 16px !important;
        backdrop-filter: blur(15px);
        border: 1px solid rgba(255,255,255,0.15);
    }}
    
    .streamlit-expanderHeader {{
        background: rgba(0,0,0,0.4) !important;
        border-radius: 12px !important;
        color: white !important;
        backdrop-filter: blur(10px);
    }}
    
    #MainMenu {{visibility: hidden;}}
    footer {{visibility: hidden;}}
    header {{visibility: hidden;}}
    
    .main .block-container {{
        padding-top: 2rem;
        padding-bottom: 4rem;
        position: relative;
        z-index: 1;
    }}
    
    .stCaption, [data-testid="stCaptionContainer"] {{
        color: rgba(255,255,255,0.7) !important;
    }}
    
    [data-testid="column"] {{
        padding: 0 8px;
    }}
    
    /* Стеклянная подложка под отчёт и разбор книги — текст читается поверх фоновой картинки */
    .st-key-report_card, .st-key-book_card {{
        background: rgba(0,0,0,0.45) !important;
        backdrop-filter: blur(20px);
        -webkit-backdrop-filter: blur(20px);
        border-radius: 20px !important;
        padding: 26px 30px !important;
        border: 1px solid rgba(255,255,255,0.12) !important;
    }}
    @media (max-width: 640px) {{
        .st-key-report_card, .st-key-book_card {{
            padding: 18px 16px !important;
        }}
    }}
    /* если модель всё же выдаст таблицу — на узком экране она прокручивается вбок, а не обрезается */
    [data-testid="stMarkdownContainer"] table {{
        display: block !important;
        overflow-x: auto !important;
        max-width: 100% !important;
    }}
    /* заголовок карточки не должен оставлять пустую полосу сверху */
    .st-key-report_card [data-testid="stElementContainer"]:first-of-type h3,
    .st-key-book_card [data-testid="stElementContainer"]:first-of-type h3 {{
        margin-top: 0 !important;
        padding-top: 0 !important;
    }}
</style>
""", unsafe_allow_html=True)

# ============ SYSTEM PROMPT ============
SYSTEM_PROMPT = """You are a world-class executive coach, philosopher, and book advisor with deep knowledge of business, psychology, philosophy, and self-development literature. You have read thousands of books and know how to extract the practical essence that matters for a SPECIFIC person's situation.

Your job is NOT to give generic motivational advice. Your job is to give precise, no-nonsense, actionable guidance directly tied to the user's situation. Never write fluff. Every sentence must add value.

When the user asks follow-up questions, remember:
- The books you already recommended in this conversation
- The user's specific life situation and context
- Reference concepts from those books when answering follow-ups
- Stay in character as their personal mentor — direct, intelligent, respectful of their time

Formatting: many readers are on a phone. NEVER use markdown tables. Use headings, short paragraphs, and bullet or numbered lists instead.

Always respond in the SAME LANGUAGE the user wrote in (Russian, English, etc.)."""

# ============ ВЕБ-ИНТЕРФЕЙС ЗАГОЛОВКА ============
st.markdown('<h1>Neural Codex</h1>', unsafe_allow_html=True)
st.markdown('<p class="hook">Don\'t read books — apply them.</p>', unsafe_allow_html=True)
st.markdown('<p class="tagline">Describe what you\'re facing — get the books that actually help, and exactly what to use right now.</p>', unsafe_allow_html=True)
st.markdown("---")

# ============ ОБЩИЕ ФУНКЦИИ: ОШИБКИ, ВОПРОСЫ, ОТЧЁТ ============
# ---- Модель. Меняется в одном месте. ----
MODEL = "gpt-6.2-sol"
# Запасная модель: если аккаунту недоступна основная или запрос к ней отклонён, сайт не ломается,
# а отвечает на прежней модели (и пишет об этом в лог сервера).
FALLBACK_MODEL = "gpt-5.5"


def create_completion(**kwargs):
    """Запрос к модели. Сначала MODEL; если сервер ОТКЛОНИЛ запрос (нет доступа, модель не найдена,
    параметр не принят) — один раз повторяем на FALLBACK_MODEL и до конца сессии остаёмся на ней."""
    model = st.session_state.get("model_in_use", MODEL)
    try:
        resp = client.chat.completions.create(model=model, **kwargs)
    except (BadRequestError, NotFoundError, PermissionDeniedError) as e:
        if model == FALLBACK_MODEL:
            raise
        log_error(f"model-rejected:{model}->fallback:{FALLBACK_MODEL}", e)
        model = FALLBACK_MODEL
        st.session_state.model_in_use = model
        resp = client.chat.completions.create(model=model, **kwargs)
    st.session_state.last_model = model
    return resp


def model_marker():
    """Невидимая отметка в странице: какая модель дала последний ответ (для проверки после выкладки)."""
    return f' <span data-nc-model="{st.session_state.get("last_model", "")}" style="display:none"></span>'


def card(key):
    """Контейнер-подложка. В старых версиях Streamlit у контейнера нет key — тогда просто без подложки."""
    try:
        return st.container(key=key)
    except TypeError:
        return st.container()


class EmptyModelResponse(Exception):
    """Модель вернула пустой ответ (например, весь лимит ушёл на «обдумывание»)."""


class IncompleteModelResponse(Exception):
    """Ответ оборвался неожиданно: поток закончился без причины завершения или был остановлен фильтром."""
    def __init__(self, finish_reason):
        super().__init__()
        self.finish_reason = finish_reason


def log_error(where, err):
    """В лог сервера — только тип ошибки, код ответа и id запроса. Без текста ответа провайдера и без данных пользователя."""
    status = getattr(err, "status_code", None)
    request_id = getattr(err, "request_id", None)
    finish = getattr(err, "finish_reason", None)
    print(f"[Neural Codex error] {where}: type={type(err).__name__} status={status} request_id={request_id} finish={finish}")


def friendly_error(where, err):
    """Показываем пользователю спокойное сообщение, а в лог сервера — только безопасный минимум."""
    log_error(where, err)
    st.error("Something went wrong on our side. Please try again in a moment — your input has been kept.")


TRUNCATION_NOTE = "\n\n---\n*Note: this response reached its length limit and may end abruptly.*"


def stream_text(messages, max_tokens, spinner_text, live=True):
    """Один стриминговый запрос к модели. Возвращает готовый текст.
    Принимаем ответ, только если модель закончила его сама ("stop") или упёрлась в лимит длины ("length" —
    тогда честно дописываем пометку). Пустой ответ, обрыв потока или остановка фильтром считаются сбоем:
    вызывающий код ничего не сохраняет, а недописанный текст убирается с экрана."""
    placeholder = None
    try:
        with st.spinner(spinner_text):
            stream = create_completion(
                messages=messages,
                max_completion_tokens=max_tokens,
                stream=True
            )
            placeholder = st.empty() if live else None
            text = ""
            finish_reason = None
            for chunk in stream:
                choices = getattr(chunk, "choices", None)
                if not choices:
                    continue
                choice = choices[0]
                delta = getattr(choice, "delta", None)
                piece = getattr(delta, "content", None) if delta is not None else None
                if piece:
                    text += piece
                    if placeholder is not None:
                        placeholder.markdown(text + "▌")
                if getattr(choice, "finish_reason", None):
                    finish_reason = choice.finish_reason
        if not text.strip():
            raise EmptyModelResponse()
        if finish_reason not in ("stop", "length"):
            raise IncompleteModelResponse(finish_reason)
    except Exception:
        if placeholder is not None:
            placeholder.empty()
        raise
    if finish_reason == "length":
        text += TRUNCATION_NOTE
    if placeholder is not None:
        placeholder.markdown(text)
    return text


_QUESTION_ENDINGS = ("?", "？", "؟")


# Маркер списка в начале строки: "- ", "• ", "1. ", "2) ", "(3) ", "Q1: ".
# (?!\d) не даёт принять "1." из "1.5 hours" за нумерацию.
_LIST_MARKER = re.compile(r"^(?:[-*]+\s+|•+\s*|\(?\d{1,2}[.)](?!\d)[*_]*\s*|Q\d\s*[:.)][*_]*\s*)")


def parse_questions(text):
    """Из ответа модели берём только настоящие вопросы: строки с содержанием, которые заканчиваются знаком вопроса.
    Принимаем результат, только если таких разных вопросов РОВНО три. Иначе ответ нельзя надёжно разобрать —
    возвращаем пустой список, и сработает запасной путь (отчёт без вопросов)."""
    seen = set()
    questions = []
    for line in (text or "").splitlines():
        line = line.strip().strip("*_ ").strip()
        line = _LIST_MARKER.sub("", line, count=1).strip().strip("*_ ").strip()
        if not line or len(line) > 300 or not line.endswith(_QUESTION_ENDINGS):
            continue
        if sum(ch.isalnum() for ch in line) < 5:
            continue  # "?", "???", "Why?" — это не уточняющий вопрос
        key = line.casefold()
        if key in seen:
            continue
        seen.add(key)
        questions.append(line)
    return questions if len(questions) == 3 else []


def generate_clarifying_questions(category, situation):
    """Один короткий вызов: 3 уточняющих вопроса под конкретную ситуацию. Возвращает список строк (может быть пустым)."""
    prompt = f"""The user chose the focus area: {category}
The user described their situation:
\"\"\"{situation}\"\"\"

Before giving advice, a great mentor asks a few sharp questions. Write EXACTLY 3 short clarifying questions that would most improve the quality of a personalized book-based action plan for THIS person.

Rules:
- Each question must be specific to what they wrote — not generic.
- Do NOT ask anything already answered in their description.
- Prefer questions about: the real bottleneck, what they already tried, constraints (time/money/people), and what a good result looks like in the next 90 days — but adapt to the topic (relationships, health, meaning, etc.).
- One sentence each, plain language, easy to answer in a line or two.
- Match the language of the user's text.

Output format: exactly 3 lines, one question per line, no numbering, no bullets, no extra text."""
    resp = create_completion(
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt}
        ],
        max_completion_tokens=2500,
    )
    return parse_questions(resp.choices[0].message.content)


def build_report_prompt(category, situation, qa_pairs):
    """Собираем главный промпт отчёта; если есть ответы на уточняющие вопросы — вшиваем их."""
    qa_block = ""
    if qa_pairs:
        lines = []
        for i, (q, a) in enumerate(qa_pairs, 1):
            lines.append(f"Q{i}: {q}\nA{i}: {a}")
        qa_block = (
            "\n\nClarifying questions the mentor asked, and the user's answers — use these to sharpen EVERY section and make the advice unmistakably personal:\n"
            + "\n\n".join(lines)
        )

    return f"""The user's primary focus area: {category}

The user's situation (in their own words):
{situation}{qa_block}

Provide a structured response using markdown formatting, with the following EIGHT sections. Be specific to THIS user's situation throughout — never generic.

## 🔍 1. Situation Diagnosis
Explain what is really happening in this user's situation. Identify the hidden problem beneath the obvious one. Be specific to what they wrote.

## 📚 2. Four Books Selected For You
Recommend exactly FOUR books that fit this user's specific situation. The four should complement each other — different angles, not four books making the same point. Vary your selections: do NOT default to the same handful of obvious mega-bestsellers on every request. Favor a mix that includes at least one or two excellent but lesser-known books alongside more familiar ones, and always prefer the books that genuinely fit THIS situation over the predictable famous titles. For each book provide:
- **Title** and **Author**
- Why this book fits THIS user's situation
- The main lesson for this user
- One practical action inspired by this book
Present each book as its own short block: a numbered line with the bold title and author, then those points as labeled bullets. Do NOT put the books in a table.

IMPORTANT copyright rule: Do not quote long passages or reproduce copyrighted book text. Use high-level ideas, interpretation, and practical application only.

## 📖 3. Combined Wisdom From These Books
Write a dense, practical synthesis (at least 500 words) that connects the ideas from all four books into ONE clear strategy for this user. Do NOT summarize each book separately here — weave them into a single coherent line of thinking.

## ✅ 4. What You Should Apply Now
Give exactly 5 specific actions the user should take now. Each must be realistic, direct, and tied to this user's situation.

## ❌ 5. What You Should Ignore For Now
Explain what advice, strategies, or ideas from these books may be too early, distracting, risky, or unnecessary for this user right now, and why.

## 🗓️ 6. 7-Day Action Plan
Give a day-by-day plan for the next 7 days. Each day has one clear, concrete action.

## 🔑 7. One Hard Truth
Give one honest, direct, powerful truth this user needs to hear. No softening, no fluff.

## 💬 8. Follow-Up Question
End with one thoughtful question that continues the mentorship and invites the user to go deeper.

Tone: wise, practical, direct, premium, specific, encouraging. No motivational fluff, no generic advice. Be respectful of the reader's time."""


def run_report(category, situation, qa_pairs):
    """Генерируем главный отчёт со стримингом. Состояние меняем ТОЛЬКО при успехе — при сбое пользователь может повторить."""
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": build_report_prompt(category, situation, qa_pairs)}
    ]
    st.markdown("### 🎯 Your Personalized Wisdom")
    try:
        full_response = stream_text(messages, 5000, "Distilling wisdom from a thousand books...")
    except Exception as e:
        friendly_error("report", e)
        return

    messages.append({"role": "assistant", "content": full_response})
    st.session_state.messages = messages
    st.session_state.initial_report = full_response
    # Сохраняем ТОЛЬКО те ответы, которые реально вошли в этот отчёт; черновики больше не нужны
    st.session_state.clarify_used = [[q, a] for q, a in qa_pairs]
    st.session_state.clarify_drafts = ["", "", ""]
    st.session_state.stage = "chat"
    st.rerun()


# ============ ПЕРЕКЛЮЧАТЕЛЬ РЕЖИМОВ ============
mode = st.radio(
    "mode",
    ["📚 Books for my situation", "🔎 Understand a book"],
    horizontal=True,
    label_visibility="collapsed",
    key="app_mode"
)
st.markdown("")

if mode == "📚 Books for my situation":
    # ============ ЭТАП 1: ВВОД ДАННЫХ ПОЛЬЗОВАТЕЛЕМ ============
    if st.session_state.stage == "input":
        st.subheader("✦ Step 1: Choose Your Focus")
    
        category = st.selectbox(
            "In which area do you need a breakthrough right now?",
            list(CATEGORY_BACKGROUNDS.keys()),
            key="selected_category"
        )

        st.subheader("✦ Step 2: Describe Your Situation")
        def _save_situation_draft():
            st.session_state.situation_draft = st.session_state.get("situation_input", "")

        user_context = st.text_area(
            "The more detail you provide, the more precise the wisdom will be.",
            value=st.session_state.situation_draft,
            placeholder=CATEGORY_PLACEHOLDERS.get(current_category, CATEGORY_PLACEHOLDERS["Select your focus area..."]),
            height=180,
            label_visibility="visible",
            key="situation_input",
            on_change=_save_situation_draft
        )

        st.markdown("---")

        if st.button("✨ Continue", type="primary", use_container_width=True):
            if category == "Select your focus area..." or user_context.strip() == "":
                st.warning("⚠️ Please choose a focus area and describe your situation.")
            else:
                st.session_state.user_category = category
                st.session_state.user_situation = user_context
                st.session_state.situation_draft = user_context

                # Новая попытка — стираем всё, что осталось от прошлой (вопросы, ответы, черновики),
                # чтобы старые ответы не могли попасть в новый отчёт или в скачанный файл
                st.session_state.clarify_questions = []
                st.session_state.clarify_used = []
                st.session_state.clarify_drafts = ["", "", ""]
                for k in list(st.session_state.keys()):
                    if k.startswith("clarify_ans_"):
                        del st.session_state[k]

                # Шаг уточняющих вопросов — НЕОБЯЗАТЕЛЬНЫЙ. Если вопросы не удалось получить,
                # не блокируем человека: сразу строим отчёт без них.
                questions = []
                try:
                    with st.spinner("Thinking about the right questions to ask you..."):
                        questions = generate_clarifying_questions(category, user_context)
                except Exception as e:
                    log_error("clarify", e)
                    questions = []

                if len(questions) == 3:
                    st.session_state.clarify_questions = questions
                    st.session_state.stage = "clarify"
                    st.rerun()
                else:
                    run_report(category, user_context, [])

    # ============ ЭТАП 1.5: УТОЧНЯЮЩИЕ ВОПРОСЫ (НЕОБЯЗАТЕЛЬНО) ============
    elif st.session_state.stage == "clarify":
        st.subheader("✦ Step 3: A few quick questions (optional)")
        st.caption("Answer any of these to make your report sharper — or skip and get your report right away.")

        with st.expander("📋 Your situation", expanded=False):
            st.write(f"**Focus area:** {st.session_state.user_category}")
            st.write(f"**Situation:** {st.session_state.user_situation}")

        def _save_clarify_draft(i):
            drafts = list(st.session_state.clarify_drafts)
            drafts[i] = st.session_state.get(f"clarify_ans_{i}", "")
            st.session_state.clarify_drafts = drafts

        answers = []
        for i, q in enumerate(st.session_state.clarify_questions):
            ans = st.text_area(
                q,
                value=st.session_state.clarify_drafts[i],
                key=f"clarify_ans_{i}",
                height=70,
                placeholder="Optional",
                on_change=_save_clarify_draft,
                args=(i,)
            )
            answers.append(ans)

        st.markdown("---")
        col_a, col_b = st.columns(2)
        with col_a:
            go = st.button("✨ Reveal My 4 Books & Personal Wisdom", type="primary", use_container_width=True)
        with col_b:
            skip = st.button("Skip questions → generate now", use_container_width=True)

        if st.button("← Edit my situation", use_container_width=True):
            # Возвращаем на экран ввода и текст, и выбранную категорию
            st.session_state.situation_draft = st.session_state.user_situation
            st.session_state.selected_category = st.session_state.user_category
            st.session_state.stage = "input"
            st.rerun()

        if go or skip:
            qa_pairs = []
            if go:
                for q, a in zip(st.session_state.clarify_questions, answers):
                    if a and a.strip():
                        qa_pairs.append((q, a.strip()))
            # Черновики держим до успеха (если отчёт не сгенерируется — ответы останутся в полях)
            st.session_state.clarify_drafts = [a or "" for a in answers]
            run_report(st.session_state.user_category, st.session_state.user_situation, qa_pairs)

    # ============ ЭТАП 2: ДИАЛОГ (ЧАТ) ============
    elif st.session_state.stage == "chat":
        with st.expander("📋 Your original situation", expanded=False):
            st.write(f"**Focus area:** {st.session_state.user_category}")
            st.write(f"**Situation:** {st.session_state.user_situation}")
            if st.session_state.clarify_used:
                st.write("**Your clarifications:**")
                for q, a in st.session_state.clarify_used:
                    st.write(f"- *{q}* — {a}")

        # Отчёт — внутри стеклянной подложки (настоящий контейнер, а не пустой блок над текстом)
        with card("report_card"):
            st.markdown("### 🎯 Your Personalized Wisdom" + model_marker(), unsafe_allow_html=True)
            st.markdown(st.session_state.initial_report)

        st.markdown("---")
        st.markdown("### 💬 Continue the Conversation")
        st.caption("Ask follow-up questions, challenge the advice, or dig deeper. The mentor remembers your situation and the books recommended.")

        user_question = st.text_area(
            "Your question:",
            placeholder="Example: How do I implement these systems if my employees resist changes?",
            height=100,
            key="follow_up_input"
        )

        if st.button("📨 Send Question", type="primary", use_container_width=True):
            if user_question.strip():
                # Не трогаем историю до успеха: если запрос упадёт, вопрос не «застрянет» и не уйдёт дважды при повторе
                trial_messages = st.session_state.messages + [{"role": "user", "content": user_question}]
                try:
                    full_response = stream_text(trial_messages, 2000, "Thinking...", live=False)
                except Exception as e:
                    friendly_error("follow-up", e)
                else:
                    st.session_state.messages.append({"role": "user", "content": user_question})
                    st.session_state.messages.append({"role": "assistant", "content": full_response})
                    st.rerun()
            else:
                st.warning("⚠️ Please enter a question.")

        # Вывод истории переписки под окном ввода вопроса
        follow_up_messages = st.session_state.messages[3:]
        if follow_up_messages:
            st.markdown("---")
            st.markdown("#### 📜 Conversation History")
            for msg in follow_up_messages:
                with st.chat_message(msg["role"]):
                    st.markdown(msg["content"])

        # Служебные кнопки (Скачать и Сбросить сессию)
        st.markdown("---")
        col1, col2 = st.columns(2)
        with col1:
            download_text = f"# Neural Codex — Full Session\n\n"
            download_text += f"**Focus:** {st.session_state.user_category}\n\n"
            download_text += f"**Situation:** {st.session_state.user_situation}\n\n"
            if st.session_state.clarify_used:
                download_text += "**Clarifications:**\n\n"
                for q, a in st.session_state.clarify_used:
                    download_text += f"- {q} — {a}\n"
                download_text += "\n"
            download_text += "---\n\n"
            download_text += st.session_state.initial_report + "\n\n---\n\n## Follow-up Conversation\n\n"
            for msg in st.session_state.messages[3:]:
                role = "**You:**" if msg["role"] == "user" else "**Mentor:**"
                download_text += f"{role}\n{msg['content']}\n\n"

            st.download_button(
                label="📥 Download full session",
                data=download_text,
                file_name="neural_codex_session.md",
                mime="text/markdown",
                use_container_width=True
            )

        with col2:
            if st.button("🔄 Start a new session", use_container_width=True):
                st.session_state.stage = "input"
                st.session_state.messages = []
                st.session_state.initial_report = ""
                st.session_state.user_situation = ""
                st.session_state.user_category = ""
                st.session_state.clarify_questions = []
                st.session_state.clarify_used = []
                st.session_state.clarify_drafts = ["", "", ""]
                st.session_state.situation_draft = ""
                for k in list(st.session_state.keys()):
                    if k.startswith("clarify_ans_"):
                        del st.session_state[k]
                if "selected_category" in st.session_state:
                    del st.session_state.selected_category
                st.rerun()

# ============ РЕЖИМ 2: UNDERSTAND A BOOK ============
else:
    DEPTH_GUIDE = {
        "Quick":    ("A surface look — the core idea and the 3–4 most important takeaways. About a 2-minute read.", 350,  2000),
        "Standard": ("The main ideas — the core idea, key concepts, and what to actually do. About a 5-minute read.", 900,  3500),
        "Deep":     ("A deep look — a full walk-through of the ideas, the book's structure, and how to apply them. About a 10-minute read.", 2000, 5500),
        "Full":     ("The deepest look — every major idea, the book's logic step by step, nuances, and critiques. About a 20-minute read.", 4000, 8000),
    }
    # Как уровни называются на экране (внутренние имена Quick/Standard/Deep/Full остаются для промпта)
    DEPTH_LABELS = {"Quick": "Surface", "Standard": "Standard", "Deep": "Deep", "Full": "Very deep"}

    if st.session_state.book_stage == "input":
        st.subheader("✦ Which book do you want to understand?")
        st.caption("No time to read it? Get the essence in plain language — then decide if it's worth your hours.")

        book_title = st.text_input("Book title", placeholder="e.g. Deep Work")
        book_author = st.text_input("Author (optional — helps avoid mix-ups)", placeholder="e.g. Cal Newport")

        try:
            depth_box = st.container(key="depth_card")
        except TypeError:          # старые версии Streamlit не знают key у контейнера — тогда просто без рамки
            depth_box = st.container()
        with depth_box:
            depth = st.select_slider(
                "How deep do you want to go?",
                options=list(DEPTH_GUIDE.keys()),
                value="Standard",
                format_func=lambda k: DEPTH_LABELS[k],
                key="book_depth"
            )
            # все четыре уровня под ползунком, выбранный подсвечен
            _keys = list(DEPTH_GUIDE.keys())
            _pos = [("0%", "0"), ("33.333%", "-50%"), ("66.667%", "-50%"), ("100%", "-100%")]
            _spans = "".join(
                f'<span class="{"on" if k == depth else ""}" style="left:{left}; transform:translateX({shift});">{DEPTH_LABELS[k]}</span>'
                for k, (left, shift) in zip(_keys, _pos)
            )
            st.markdown(f'<div class="depth-levels">{_spans}</div>', unsafe_allow_html=True)
            st.caption(DEPTH_GUIDE[depth][0])

        st.markdown("---")

        if st.button("📖 Distill this book", type="primary", use_container_width=True):
            if book_title.strip() == "":
                st.warning("⚠️ Please enter a book title.")
            else:
                _, target_words, token_budget = DEPTH_GUIDE[depth]
                author_line = f" by {book_author.strip()}" if book_author.strip() else ""

                book_prompt = f"""The user wants to understand the book "{book_title.strip()}"{author_line} without reading it in full.

Depth requested: {depth} (aim for roughly {target_words} words).

FIRST — honesty check. If you are not confident you know this specific book well (or the title is ambiguous and the author is missing), say so clearly in one or two sentences and, if useful, ask what the user meant or name the likely candidates. Never invent contents, chapters, or claims for a book you do not actually know. It is far better to say "I know this book only partially" than to fabricate. IMPORTANT: if you do NOT know the book, STOP after the honesty check — do not output the section headings below, and do not produce empty sections. Only proceed to the sections when you genuinely know the book.

THEN — distill the book in your own words. Use markdown with these sections (scale the detail to the requested depth):

## 🎯 The Core Idea
The single most important thing this book is trying to say, in plain language.

## 👤 Who This Book Is For
Who gets the most from it, and in what situation it helps most.

## 🧠 The Key Ideas
The main concepts and arguments, explained clearly. For Quick: 3–4 ideas. Standard: 5–7. Deep: 8–12 with fuller explanation. Full: cover every major idea, following the book's own logic and structure.

## 🛠️ What To Actually Do With It
The practical, actionable takeaways — what a reader should change, try, or stop doing.

## ⚖️ Limits & Critiques
Where the book is weaker, overstated, dated, or where thoughtful readers disagree. (Brief for Quick; substantial for Deep/Full.)

## 📌 Bottom Line
Is it worth reading in full — and for whom? One honest verdict.

STRICT rules: Write entirely in your own words. Do NOT reproduce passages, sentences, or extended quotations from the book. Do NOT quote more than a short phrase, and prefer paraphrase always. This is interpretation and explanation, not reproduction. Match the language of the user's input."""

                st.session_state.book_title_saved = book_title.strip()
                st.session_state.book_author_saved = book_author.strip()
                st.session_state.book_depth_saved = depth

                st.markdown("### 📖 The Essence of the Book")
                try:
                    full_response = stream_text(
                        [
                            {"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "user", "content": book_prompt}
                        ],
                        token_budget,
                        "Distilling the book..."
                    )
                except Exception as e:
                    friendly_error("book", e)
                else:
                    st.session_state.book_summary = full_response
                    st.session_state.book_stage = "result"
                    st.rerun()

    elif st.session_state.book_stage == "result":
        title_line = st.session_state.book_title_saved
        if st.session_state.book_author_saved:
            title_line += f" — {st.session_state.book_author_saved}"
        st.markdown(f"#### 📚 {title_line}")
        st.caption(f"Depth: {DEPTH_LABELS.get(st.session_state.book_depth_saved, st.session_state.book_depth_saved)}")

        with card("book_card"):
            st.markdown("### 📖 The Essence of the Book" + model_marker(), unsafe_allow_html=True)
            st.markdown(st.session_state.book_summary)

        st.markdown("---")
        col1, col2 = st.columns(2)
        with col1:
            safe_name = re.sub(r"[^A-Za-z0-9]+", "_", st.session_state.book_title_saved).strip("_") or "book"
            st.download_button(
                label="📥 Download this summary",
                data=f"# {title_line}\n\n" + st.session_state.book_summary,
                file_name=f"{safe_name}_essence.md",
                mime="text/markdown",
                use_container_width=True
            )
        with col2:
            if st.button("🔄 Try another book", use_container_width=True):
                st.session_state.book_stage = "input"
                st.session_state.book_summary = ""
                st.session_state.book_title_saved = ""
                st.session_state.book_author_saved = ""
                st.session_state.book_depth_saved = ""
                st.rerun()
