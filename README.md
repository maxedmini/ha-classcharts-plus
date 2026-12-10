# Class Charts Plus for Home Assistant

Class Charts (parent account) in Home Assistant: timetable, homework, behaviour points — and you can **tick homework off** from Home Assistant.

Built on [skid88/Classcharts](https://github.com/skid88/Classcharts) (MIT). Uses its own domain, `classcharts_plus`, so it can run alongside the original.

## What's added

- **Homework to-do list** (`todo.*_homework`): every homework item, with due date. Ticking an item marks it complete in Class Charts; unticking reverses it. Works with the built-in To-do list card.
- **Homework card** (`custom:classcharts-homework-card`): lists homework with colour-coded due dates. Tapping the tick circle asks "Mark as done?" before anything is sent to Class Charts; tapping the text expands it to show the full homework description. Loaded automatically by the integration: nothing to add under Resources.
- **Instant ticks**: once Class Charts accepts a tick, the to-do list and homework sensors update straight away; the full refresh runs in the background.
- **Announcements sensor** (`sensor.*_announcements`): how many announcements there are, with each one's title, text, teacher, date, pinned flag and attachment links in its `announcements` attribute (pinned first, then newest).
- **`classcharts_plus.set_homework_done`** action: `status_id` + `done: true/false`. Only sends a request if the state actually needs changing.
- **`status_id`** on each entry in the homework sensors' `homework_list` attribute.
- **Fix:** Outstanding / Due / Completed homework sensors count a rolling 7 days, instead of Class Charts' school-week counters that missed homework due next week.

## How ticking works

The parent web app calls `GET /apiv2parent/homeworkticked/{status_id}?pupil_id={pupil_id}`, which toggles the tick. `status_id` is the homework's `status.id`, not the homework id.

## Automations

Event entities fire once for each new item, so they suit "tell me when…" automations. They remember what they've seen across restarts and fire for items that arrived while Home Assistant was off; on first setup they record what's already there without firing.

| Entity | Event types | Event data |
|---|---|---|
| `event.*_new_announcement` | `new_announcement` | `title`, `text`, `teacher`, `date`, `attachments` (count) |
| `event.*_new_homework` | `new_homework` | `subject`, `title`, `description`, `teacher`, `issue_date`, `due_date`, `status_id` |
| `event.*_behaviour_point` | `positive`, `negative` | `points`, `reason`, `teacher`, `lesson`, `note`, `date` |
| `event.*_new_detention` | `new_detention` | `date`, `time`, `length`, `location`, `type`, `reason`, `subject`, `teacher`, `notes`, `status` |

`binary_sensor.*_school_day_today` and `binary_sensor.*_school_day_tomorrow` are on when the Class Charts timetable has lessons that day, so they follow INSET days and timetable changes the school enters. They're unknown (not off) if Class Charts returned no timetable for that day. Attributes: `lessons`, `first_lesson`, `first_lesson_start`, `last_lesson_end`.

`sensor.*_detentions` counts upcoming detentions (pending, today or later). Attributes: `next`, the dashboard's `attended` / `not_attended` / `pending` / `upscaled` counts, and recent `detentions`.

`sensor.*_homework_due_tomorrow` counts homework due tomorrow that isn't ticked, with the list in its `homework` and `summary` attributes. For an evening reminder, trigger at a time and check the sensor is above 0.

## Homework card

```yaml
type: custom:classcharts-homework-card
entity: todo.your_childs_homework
title: Homework          # optional
show_completed: true     # optional: list done items, which can be unticked
confirm: true            # optional: set false to tick without asking
```

## Announcements card

```yaml
type: custom:classcharts-announcements-card
entity: sensor.your_childs_announcements
title: Announcements     # optional
max: 5                   # optional
```

Tap an announcement to read it and open its attachments.

## Install (HACS)

HACS → three dots → Custom repositories → add this repo as **Integration** → download → restart → Settings → Devices & services → Add integration → **Class Charts Plus**.
