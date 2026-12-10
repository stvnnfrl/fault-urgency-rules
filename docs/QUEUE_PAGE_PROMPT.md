# Prompts for the morning fault queue page (app.py)

Give these to an AI assistant, in order, along with classify.py, urgency_model.py,
book.py, the acceptance CSV and the slots CSV.

## 1. First request

> Write a Streamlit page called app.py that sorts the "Acceptance Test Messages into a Morning fault" queue:
> - Use my classify.py script to tag each message, and read the results from classified_messages.csv. Show one main table with message_id, received_at, urgency, fix path, booked slot and service center. 
> - Sort by urgency first (safety_urgent, then soon, then routine), then by received_at oldest first (FIFO). If a message has no received_at, use the current time. 
> - Add a count bar with total processed, safety_urgent and booked.
> - Add a paste box that runs the pasted message through my classify.py, my Pydantic model and my booking tool, then puts it in the same table. Do not use a fixed lookup.
>
> A new CSV will come in every morning. Keep the Acceptance Test file in its own folder, like data/acceptance/, so it never mixes with the overnight batches.

## 2. Follow-up changes

- Never save a booking dated in the past. Hold the message as not booked until a current slots file is added.
- Have the classify prompt return a one-line reason with the tag, save it in classified_messages.csv, and show it next to urgency.
- Keep this prompt in the repo.

## Choices made during the build

- Unclassified messages are listed first for manual review.
- Acceptance bookings never use up overnight slots.
