# Схема `manifest.yaml`

Манифест описывает плагин QuestForge (данные/сниппеты/квесты).

## Пример

```yaml
name: reputation
version: "1.0.0"
author: "AuthorName"
description: "Сниппеты для системы репутации"

blocks:
  - name: add_rep
    ru: "Репутация: добавить"
    category: act
    description: "Добавляет репутацию"
    attributes:
      - key: amount
        ru: Количество
        type: number
        required: true
        default: "1"
    expand: |
      <some_xml action="rep_add" amount="{amount}"/>

quests:
  - quests/intro.xml
```

## Поля верхнего уровня

| Поле | Тип | Обязательно | Описание |
|---|---|---:|---|
| `name` | string | да | Уникальный ID плагина. Совпадает с именем папки. |
| `version` | string | да | SemVer `X.Y.Z`. |
| `author` | string | да | Автор/команда. |
| `description` | string | да | Короткое описание. |
| `blocks` | list | нет | Сниппеты/блоки. |
| `quests` | list[string] | нет | Относительные пути к XML-квестам внутри папки плагина. |

## Поля `blocks[]`

| Поле | Тип | Обязательно | Описание |
|---|---|---:|---|
| `name` | string | да | ID блока (уникален внутри плагина). |
| `expand` | string | да | Текст/шаблон развёртки (обычно XML). |
| `kind` | string | нет | Тип блока (по контракту QuestForge, например `s`). |
| `ru` | string | нет | Отображаемое имя. |
| `category` | string | нет | Категория блока. |
| `description` | string | нет | Описание блока. |
| `attrs` / `attributes` | list | нет | Атрибуты блока. |

## Поля `attrs[]` / `attributes[]`

| Поле | Тип | Обязательно | Описание |
|---|---|---:|---|
| `key` | string | да | Ключ атрибута. |
| `type` | string | да | Тип (`string`, `number`, `boolean`, `enum` и т.д. по контракту QuestForge). |
| `ru` | string | нет | Отображаемое имя. |
| `required` | bool | нет | Обязательность. |
| `default` | string/number/bool | нет | Значение по умолчанию. |
| `options` | list | нет | Варианты (для enum). |

## Ограничения валидатора

- Только `manifest.yaml` (каноническое имя).
- Пути в `quests[]`: относительные, без `..`, без абсолютных путей, без `\`.
- Нет symlink'ов и лишних файлов.
- XML должен быть well-formed UTF-8.
- Лимиты: размер/количество файлов и разумные длины полей.