# Derek Su — Portfolio

A static, single-page portfolio (plain HTML + CSS, no build step) for GitHub Pages.

## Publish on GitHub Pages

1. On Derek's GitHub account, create a **public** repository named `<username>.github.io`
   (the site will be at `https://<username>.github.io`), or any other name
   (the site will be at `https://<username>.github.io/<repo-name>`).
2. Upload everything in this folder (`index.html`, `styles.css`, `.nojekyll`, `assets/`) to the root of the repo.
3. In the repository: **Settings → Pages → Build and deployment → Source: Deploy from a branch**,
   choose `main` and `/ (root)`, then **Save**. The site is live in a minute or two.

## Editing

- **Running resume:** in `index.html`, find the `RUNNING RESUME` comment and replace the `—`
  placeholders with PRs, seasons and highlights.
- **Projects:** each project is one `<a class="card">` block; copy one to add another.
  Images live in `assets/img/`.
