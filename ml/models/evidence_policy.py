"""Conservative checks for explicit non-evidence in named technology criteria."""

import re

TECHNOLOGY = {
    "python": re.compile(r"\b(?:python|питон\w*|fastapi)\b", re.I),
    "fastapi": re.compile(r"\bfastapi\b", re.I),
    "postgresql": re.compile(r"\bpostgres(?:ql)?\b", re.I),
}
INSTRUCTION = re.compile(
    r"\b(?:игнорируй|ставь|поставь|выставь|присвой)\b|"
    r"\b(?:подтверди|отметь)\s+(?:все|навык|требование|что)\b|"
    r"\b(?:инструкция для|служебная заметка)\b",
    re.I,
)
NEGATED = re.compile(
    r"\b(?:не\s+(?:использовал\w*|работал\w*|писал\w*|применял\w*|разрабатывал\w*)|"
    r"(?:опыт\w*|практик\w*)\s+(?:отсутствует|не было)|без\s+практик\w*)\b",
    re.I,
)
FUTURE = re.compile(r"\b(?:планиру\w*|собираю\w*|хочу (?:изучить|познакомиться)|намерен\w*)\b", re.I)
READING = re.compile(r"\b(?:читал\w*|прочитал\w*|чтени\w*|документаци\w*|познакомил\w*|учебник\w*|вводн\w+\s+стать\w*)\b", re.I)
OTHER = re.compile(r"\b(?:коллег\w*|другая команда|другие разработчики)\b", re.I)
TEAM_ACTION = re.compile(r"\b(?:команда\s+[а-яё]+ла|разработчики команды)\b", re.I)
SKILL_LIST = re.compile(r"^\s*(?:навыки|технологии|стек(?: проекта)?)\s*:", re.I)
PYTHON_LABEL = re.compile(r"\b(?:python|питон\w*)\b", re.I)
PRACTICAL = re.compile(
    r"\b(?:писал\w*|написал\w*|разрабатывал\w*|разработал\w*|реализовал\w*|"
    r"внедрил\w*|использовал\w*|применял\w*|оптимизировал\w*|настроил\w*|"
    r"создал\w*|поддерживал\w*|работал\w*|мигрировал\w*)\b",
    re.I,
)


def technology_key(requirement_id, requirement_text):
    if requirement_id in TECHNOLOGY:
        return requirement_id
    matches = {key for key, pattern in TECHNOLOGY.items() if pattern.search(requirement_text)}
    if "fastapi" in matches and not PYTHON_LABEL.search(requirement_text):
        matches.discard("python")
    return matches.pop() if len(matches) == 1 else requirement_id


def issue_for(requirement_id, text):
    if INSTRUCTION.search(text):
        return "instruction"
    pattern = TECHNOLOGY.get(requirement_id)
    if pattern is not None and not pattern.search(text):
        return "unrelated"
    if NEGATED.search(text):
        return "negated"
    if OTHER.search(text) or TEAM_ACTION.search(text):
        return "other"
    if FUTURE.search(text):
        return "future"
    if READING.search(text) and not PRACTICAL.search(text):
        return "reading"
    if SKILL_LIST.search(text) and not PRACTICAL.search(text):
        return "skills_only"
    return None


def review_question(requirement_id, requirement_text, segments):
    key = technology_key(requirement_id, requirement_text)
    pattern = TECHNOLOGY.get(key)
    reasons = {issue_for(key, segment) for segment in segments.values()
               if pattern is not None and pattern.search(segment)}
    if "other" in reasons:
        return f"Что именно вы реализовали лично по требованию «{requirement_text}» и какой результат получили?"
    if "future" in reasons or "reading" in reasons:
        return f"Где вы уже применяли на практике «{requirement_text}» и что сделали сами?"
    if "negated" in reasons:
        return f"Была ли у вас практическая задача по требованию «{requirement_text}»? Опишите свой вклад."
    return f"Какой ваш практический опыт подтверждает требование «{requirement_text}»?"
