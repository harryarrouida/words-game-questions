# Words Game questions

New questions for the Words Game app, written by AI. The app downloads `questions.json` by itself.

Four times a day, GitHub runs `update.py`. It asks Google's Gemini for new words, phrases and sentences, then has Gemini answer them without seeing the right answers. Anything with a wrong meaning, or with more than one possible answer, is dropped. No person reads the questions before they are published, so some mistakes can still get through.

- `questions.json`: the questions. Only the newest few thousand are kept.
- `topics.txt`: what the questions can be about. Each run picks some at random.
- `built_in.json`: the words that are already in the app, so that they are not repeated.

To remove a bad question, delete its line in `questions.json`. To add questions now, open **Actions > Write new questions > Run workflow**.

The Gemini key is kept in the repository secret `GEMINI_API_KEY`.
