# Class Charts Plus for Home Assistant

Class Charts (parent account) in Home Assistant: timetable, homework, behaviour points — and you can **tick homework off** from Home Assistant.

Built on [skid88/Classcharts](https://github.com/skid88/Classcharts) (MIT). Uses its own domain, `classcharts_plus`, so it can run alongside the original.

## What's added

- **Homework to-do list** (`todo.*_homework`): every homework item, with due date. Ticking an item marks it complete in Class Charts; unticking reverses it. Works with the built-in To-do list card.
- **`classcharts_plus.set_homework_done`** action: `status_id` + `done: true/false`. Only sends a request if the state actually needs changing.
- **`status_id`** on each entry in the homework sensors' `homework_list` attribute.
- **Fix:** Outstanding / Due / Completed homework sensors count a rolling 7 days, instead of Class Charts' school-week counters that missed homework due next week.

## How ticking works

The parent web app calls `GET /apiv2parent/homeworkticked/{status_id}?pupil_id={pupil_id}`, which toggles the tick. `status_id` is the homework's `status.id`, not the homework id.

## Install (HACS)

HACS → three dots → Custom repositories → add this repo as **Integration** → download → restart → Settings → Devices & services → Add integration → **Class Charts Plus**.
