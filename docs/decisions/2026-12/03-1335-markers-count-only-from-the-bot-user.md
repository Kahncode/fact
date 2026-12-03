# fact's hidden markers count only in what the App's bot user wrote

**What:** `fact.core.github.authorship` decides whether a comment, review or issue (as the REST API returns it) was written by fact: `by_app(item, slug)` is true when `user.type` is `Bot` and `user.login` is `<slug>[bot]` (case-insensitive, `bot_login(slug)`), with `slug` from `GitHubApp.app_info()`. `app_bodies(items, slug)` joins the bodies of those items only. Every marker search goes through them: `post_comment` and the reply markers (`activities/conversation.py`), `fact:ignored` (`outsiders.reply_once`, from the answer and review waits), the cost comment (`find_cost_comment`) and `fact:proposed` and `fact:superseded` (`tasks/github_creates.py`, where `GitHubIssueCreates` needs the source's `app`).

**Why:** anyone can type `<!-- fact:... -->` into their own comment or issue, which silenced fact (for example the after-merge review request `merge_all` relies on) or made it PATCH someone else's comment as the cost comment.

**Choices:** the task allowed the bot login or the comment's `performed_via_github_app` id. The login and `Bot` type were chosen: no person can register a `[bot]` login, while GitHub sets `performed_via_github_app` on what a person writes through the App with a user token too, so it does not prove the App's bot wrote the item.
