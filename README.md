# Words Game questions

New words for the Words Game app, written by AI. The app downloads `questions.json` by itself.

Three times a day, GitHub runs `update.py`. It asks an AI model on [Groq](https://groq.com) for new words with their Arabic meaning, then has it translate them again without seeing the first meaning. Words where the two disagree are dropped. No person reads the words before they are published, so some mistakes can still get through.

- `questions.json`: the questions. Only the newest 2,400 words are kept. The app has its own phrases and sentences, so those lists are empty.
- `topics.txt`: what the words can be about. Each run picks some at random.
- `built_in.json`: the words that are already in the app, so that they are not repeated. Some are shown to the AI as examples.

To remove a bad word, delete its line in `questions.json`. To add words now, open **Actions > Write new questions > Run workflow**.

The Groq key is kept in the repository secret `GROQ_API_KEY`.
