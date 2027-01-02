# Emerus website

The landing page at https://heyemerus.vercel.app.

- `src` is what you edit: `page.html`, `main.js`, `img`, `fonts`.
- `site` is the finished page. `build.py` writes it, so don't edit it by hand.

Build it from `src`:

```
python3 build.py --url https://heyemerus.vercel.app --download https://github.com/siddhayearnav/Emerus/releases/download/v0.7.2/Emerus-Setup-0.7.2-with-barks.exe
```

Without `--download`, the buttons say "Coming soon". The Download button goes to `/download`, which `site/vercel.json` sends to the setup file, so a new version only needs a new link.

The fonts are Inter and Jersey 10, both under the SIL Open Font License (see `src/fonts`).
