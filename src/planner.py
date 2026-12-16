"""Russian offline commands for Луч. Plans only. Never executes UI actions."""
from __future__ import annotations

import re
import unicodedata


_NUMBER_WORDS = {
    word: i for i, word in enumerate(
        "ноль один два три четыре пять шесть семь восемь девять десять одиннадцать "
        "двенадцать тринадцать четырнадцать пятнадцать шестнадцать семнадцать "
        "восемнадцать девятнадцать".split()
    )
}
_NUMBER_WORDS.update({"нуль": 0, "одну": 1, "одна": 1, "две": 2})
for _i, _word in enumerate("двадцать тридцать сорок пятьдесят шестьдесят семьдесят восемьдесят девяносто".split(), 2):
    _NUMBER_WORDS[_word] = _i * 10
for _i, _word in enumerate("сто двести триста четыреста пятьсот шестьсот семьсот восемьсот девятьсот".split(), 1):
    _NUMBER_WORDS[_word] = _i * 100


def _numbers(words: list[str]) -> list[str]:
    """Keep «один два» separate, combine «сто двадцать два»."""
    out = []
    i = 0
    while i < len(words):
        n = _NUMBER_WORDS.get(words[i])
        if n is None:
            out.append(words[i])
        else:
            if n >= 100 and i + 1 < len(words) and 0 < _NUMBER_WORDS.get(words[i + 1], 0) < 100:
                i += 1
                n += _NUMBER_WORDS[words[i]]
            if 20 <= n % 100 and n % 10 == 0 and i + 1 < len(words) and 0 < _NUMBER_WORDS.get(words[i + 1], 0) < 10:
                i += 1
                n += _NUMBER_WORDS[words[i]]
            out.append(str(n))
        i += 1
    return out


_ROLES = {
    "кнопка": {"button", "splitbutton", "togglebutton"},
    "поле": {"edit", "document", "textbox", "combobox"},
    "ссылка": {"hyperlink", "link"},
    "вкладка": {"tabitem"},
    "флажок": {"checkbox"},
    "пункт": {"menuitem", "listitem", "treeitem"},
}
_FORMS = {
    "кнопку": "кнопка", "кнопке": "кнопка", "кнопки": "кнопка", "кнопочку": "кнопка",
    "вкладку": "вкладка", "вкладке": "вкладка", "ссылку": "ссылка", "ссылке": "ссылка",
    "галочку": "флажок", "галочка": "флажок", "чекбокс": "флажок", "полю": "поле",
    "синюю": "синяя", "синей": "синяя", "зеленую": "зеленая", "зеленой": "зеленая",
    "красную": "красная", "красной": "красная", "желтую": "желтая", "желтой": "желтая",
}
_SYMBOL = {"плюс": "+", "минус": "-", "равно": "=", "процент": "%", "разделить": "/", "умножить": "*"}


def _clean(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().replace("ё", "е").split())


def _tokens(text: str) -> list[str]:
    s = _clean(text).translate(str.maketrans({"×": "*", "÷": "/", "−": "-"}))
    words = re.findall(r"[\w]+|[+*/=%-]", s)
    return _numbers([_FORMS.get(w, _SYMBOL.get(w, w)) for w in words])


def _role(item: dict) -> str:
    return _clean(str(item.get("role", ""))).removesuffix("control")


def _name(item: dict) -> str:
    return str(item.get("name") or "").strip()


def _trim_role(tokens: list[str]) -> tuple[str | None, list[str]]:
    if tokens and tokens[0] in _ROLES:
        return tokens[0], tokens[1:]
    if tokens and tokens[-1] in _ROLES:
        return tokens[-1], tokens[:-1]
    return None, tokens


def _unique(matches: list[dict]) -> dict:
    if len(matches) == 1:
        return matches[0]
    # UI Automation can return a button and its child caption at one point.
    first = matches[0]
    if all(abs(row["x"] - first["x"]) <= 2 and abs(row["y"] - first["y"]) <= 2 for row in matches):
        return first
    raise ValueError("Есть несколько совпадений. Скажи «покажи номера», затем укажи номер.")


_OVERLAY_NUMBER = re.compile(
    r"^(?:(?:кнопк[ауы]|элемент)\s+)?(?:под\s+)?(?:номер(?:ом)?\b|no\.?(?=\s*\d)|#)\s*(.*)$"
)


def resolve(label: str, items: list[dict]) -> dict:
    """Resolve visible label or overlay number. Never guess between duplicates."""
    target = _clean(label).strip("«»“”\"' ")
    if not target:
        raise ValueError("Укажи название или номер элемента.")
    overlay = _OVERLAY_NUMBER.fullmatch(target)
    if overlay:
        number = " ".join(_numbers(overlay[1].split()))
        if number.isdecimal() and len(number) <= 5 and 1 <= int(number) <= len(items):
            return items[int(number) - 1]
        if not number or any(ch.isdecimal() for ch in number):
            raise ValueError("Такого номера нет. Скажи «покажи номера».")

    exact = [row for row in items if _clean(_name(row)) == target]
    if exact:
        return _unique(exact)
    query = _tokens(target)
    if not query:
        raise ValueError("Укажи название или номер элемента.")
    role, core = _trim_role(query)
    ranked: dict[int, list[dict]] = {}
    for row in items:
        words = _tokens(_name(row))
        title_role, title_core = _trim_role(words)
        actual_role = _role(row)
        if role and actual_role not in _ROLES[role] and role != title_role and actual_role not in {"ocr", "text", ""}:
            continue
        if words == query:
            score = 4
        elif core and core == title_core:
            score = 3
        elif role and actual_role in _ROLES[role] and (not core or (role == "поле" and core == ["ввода"])):
            score = 2
        # A visible shortcut may follow a caption. Other continuations can change
        # its meaning (e.g. «Удалить всё») and are never inferred for a click.
        elif (core and title_core[:len(core)] == core and len(title_core) > len(core)
              and title_core[len(core)] in {"ctrl", "alt", "shift"}):
            score = 1
        else:
            continue
        ranked.setdefault(score, []).append(row)
    if not ranked:
        raise ValueError(f"Не вижу «{label[:60]}». Скажи «покажи номера» или уточни название.")
    return _unique(ranked[max(ranked)])


_KEYS = {
    "enter": "ввод|вводе|энтер|ентер|энтере|ретерн", "tab": "таб|тэб|табуляция|табуляцию",
    "esc": "escape|эскейп|ескейп|эск|эскэйп", "space": "пробел|пробела",
    "backspace": "бэкспейс|бекспейс|бэк спейс|бек спейс|стереть символ",
    "up": "вверх", "down": "вниз", "left": "влево|налево", "right": "вправо|направо",
    "home": "хоум|в начало", "end": "энд|в конец",
    "pageup": "page up|пейдж ап|страница вверх", "pagedown": "page down|пейдж даун|страница вниз",
    "ctrl+a": "выдели все|выделить все", "ctrl+c": "скопируй|скопировать",
    "ctrl+f": "открой поиск", "ctrl+z": "отмени ввод|отмени последнее действие",
}
_KEY_ALIASES = {form: key for key, aliases in _KEYS.items() for form in [key, *aliases.split("|")]}
_LETTERS = {"a": "a", "а": "a", "эй": "a", "c": "c", "с": "c", "си": "c", "ц": "c",
            "f": "f", "ф": "f", "эф": "f", "z": "z", "з": "z", "зет": "z", "зэд": "z"}


def _key(label: str) -> str | None:
    name = re.sub(r"^(?:клавиш[ауы]|сочетание клавиш|комбинацию|стрелк[ау])\s+", "", label)
    combo = re.fullmatch(r"(?:ctrl|control|контрол|контроль|контрл|ктрл)\s*(?:\+|плюс)?\s*(\w+)", name)
    if combo and combo[1] in _LETTERS:
        return "ctrl+" + _LETTERS[combo[1]]
    return _KEY_ALIASES.get(name)


_PREFIX = re.compile(r"^(?:(?:луч|пожалуйста|давай|сначала)[,!:]?\s+)+", re.I)
_STOP = {"стоп", "остановись", "останови", "хватит", "прекрати", "отмена", "отмени", "отбой", "stop"}
_TYPE = re.compile(r"^(?:напиши|набери|введи|впиши|напечатай|печатай|диктую|вставь текст)(?:[ ]*:[ ]?|[ ])(.*)$", re.I | re.S)
_SHOW = r"(?:покажи|найди|обведи|выдели|подсвети|укажи)(?:,?\s+где)?|где"
_CLICK = r"нажми(?:те)?|кликни|клик|щелкни|жми|выбери|ткни"
_DOUBLE = r"двойной (?:клик|щелчок)|дважды (?:кликни|нажми|щелкни)|(?:нажми|щелкни|кликни) (?:дважды|два раза)"
_TARGET = re.compile(rf"^(?:(?P<double>{_DOUBLE})|(?P<click>{_CLICK})|(?P<show>{_SHOW}))[\s,:]+(?P<label>.+)$")
_SCROLL = re.compile(r"(?:прокрути|прокрутка|пролистай|листай|проскролль|скролл|скролль)"
                     r"(?: страницу| окно| список)? (вниз|вверх)(?: (?:на )?(.+?)(?: (?:раза?|шаг(?:а|ов)?))?)?")
_READ = re.compile(r"(?:прочитай|озвучь|перечисли|читай)(?: (.*))?")
_SCREEN = {"что на экране", "что в окне", "что ты видишь", "что видишь", "что здесь", "что открыто",
           "что на экране сейчас", "что написано на экране", "что ты видишь на экране", "опиши экран", "опиши окно"}
_NUMBER_LABELS = {"номера", "все номера", "кнопки", "все кнопки", "все элементы", "элементы", "метки",
                  "номера кнопок", "номера элементов", "нумерацию", "все на экране"}


def _describe(subject: str, items: list[dict]) -> dict:
    if subject in {"", "все", "все элементы", "экран", "окно", "текст", "текст на экране", "на экране"} | _SCREEN:
        rows = items
    elif subject in {"кнопки", "все кнопки", "названия кнопок"}:
        rows = [r for r in items if _role(r) in _ROLES["кнопка"] or "кнопка" in _tokens(_name(r))]
    else:
        rows = [resolve(subject, items)]
    names = list(dict.fromkeys(_name(r) for r in rows if _name(r)))
    if not names:
        raise ValueError("В выбранном окне нет доступных подписей.")
    result = ". ".join(names[:15])
    if len(result) > 540:
        result = result[:539] + "…"
    elif len(names) > 15:
        result += f". Ещё {len(names) - 15}."
    return {"op": "say", "text": result}


def _command(part: str, items: list[dict], size: tuple[int, int]) -> dict:
    raw = _PREFIX.sub("", part.lstrip())
    typing = _TYPE.match(raw)
    if typing:
        value = typing[1]
        if not value.strip() or len(value) > 2000 or any(ord(char) < 32 for char in value):
            raise ValueError("После «напиши» укажи одну строку до 2000 символов.")
        return {"op": "type", "text": value}
    s = _clean(raw).strip(".,!?…;: ")
    s = re.sub(r"[, ]+пожалуйста$", "", s)
    if s in _STOP:
        return {"op": "stop"}
    if s in _SCREEN:
        return _describe("", items)
    if s in {"выдели все", "скопируй", "открой поиск", "отмени ввод", "отмени последнее действие"}:
        return {"op": "key", "key": _KEY_ALIASES[s]}
    launch = re.fullmatch(r"(?:открой|запусти|включи|открыть)(?: приложение)? (блокнот|калькулятор|notepad|calc)", s)
    if launch:
        return {"op": "launch", "app": "notepad" if launch[1] in {"блокнот", "notepad"} else "calc"}
    scroll = _SCROLL.fullmatch(s)
    if scroll:
        amount = " ".join(_numbers((scroll[2] or "3").split()))
        if not amount.isdecimal() or len(amount) > 2 or not 1 <= int(amount) <= 10:
            raise ValueError("Укажи от 1 до 10 шагов прокрутки.")
        return {"op": "scroll", "amount": int(amount) * (1 if scroll[1] == "вверх" else -1)}
    reading = _READ.fullmatch(s)
    if reading:
        return _describe(reading[1] or "", items)
    if s in {"номера", "метки", "нумерация"}:
        return {"op": "numbers"}
    command = _TARGET.fullmatch(s)
    if command:
        op = "double" if command["double"] else "click" if command["click"] else "show"
        label = re.sub(r"^(?:(?:на|по|мне|где|находится|тут|здесь),?\s+)+", "", command["label"])
        if op == "show" and label in _NUMBER_LABELS:
            return {"op": "numbers"}
        if op == "click" and (key := _key(label)):
            return {"op": "key", "key": key}
        row = resolve(label, items)
        x, y = round(row["x"]), round(row["y"])
        if not (0 <= x < size[0] and 0 <= y < size[1]):
            raise ValueError("Этот элемент за пределами окна. Прокрути страницу.")
        return {"op": op, "x": x, "y": y, "label": _name(row) or label}
    raise ValueError("Не понял команду. Попробуй «покажи номера» или «нажми Добавить».")


_SEPARATOR = re.compile(r"(?<!\s)(?:\s*[,;]\s*|\s+)(?:и\s+)?(?:затем|потом|после этого)[,:\s]+", re.I)


def _split(text: str) -> list[str]:
    """Allow quoted separators and ordinary dictation such as «приду потом домой»."""
    result = []
    pos = 0
    for sep in _SEPARATOR.finditer(text):
        before = text[pos:sep.start()]
        if (before.count("«") > before.count("»") or before.count('"') % 2
                or before.count("“") > before.count("”")):
            continue
        if _TYPE.match(_PREFIX.sub("", before.lstrip())):
            after = _clean(_PREFIX.sub("", text[sep.end():]))
            if not (re.match(rf"(?:{_SHOW}|{_CLICK}|{_DOUBLE}|прокрути|пролистай|напиши|набери|введи|прочитай)\b", after)
                    or after in _STOP):
                continue
        result.append(before)
        pos = sep.end()
    result.append(text[pos:])
    return result


def plan(text: str, items: list[dict], size: tuple[int, int]) -> list[dict]:
    """Return one bounded plan against this observation. Reject partial chains."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Введи или произнеси команду.")
    if len(text) > 4096:
        raise ValueError("Слишком длинная команда. Раздели её на части.")
    parts = _split(text)
    if any(_clean(_PREFIX.sub("", part.lstrip())).strip(".,!?…;: ") in _STOP for part in parts):
        return [{"op": "stop"}]
    if len(parts) > 8:
        raise ValueError("В одной команде можно указать до 8 шагов.")
    actions = [_command(part, items, size) for part in parts]
    if any(a["op"] == "stop" for a in actions):
        return [{"op": "stop"}]
    if len(actions) > 1 and any(a["op"] == "launch" for a in actions):
        raise ValueError("Открой приложение отдельно, затем выбери его окно.")
    return actions
