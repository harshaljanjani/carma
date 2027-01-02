### Running and releasing it

**Decision (One container image, Compose for a laptop, Kubernetes for more than one copy):** The API, the chat
page, and the dealer page run from the same image. `docker compose --profile app up` starts all of it on one
machine. The Kubernetes files add three copies of the API and a release script that tries a new version on a few
customers first. No hosted copy is offered, because no free host can run the model.

| Choice | Why | Rejected |
|--------|-----|----------|
| One image for three programs | they share their code, so they can never be out of step | an image each, which means three builds and three things to patch |
| Plain Kubernetes files with Kustomize | built into `kubectl`, and the only difference between setups is whether a model runs | Helm, a template language for two variants |
| A release script of 35 lines | it asks the app's own `turns` table whether the new version is worse | Argo Rollouts or Flagger; each adds a controller and expects a metrics server |

### What the image and the cluster do not allow

1. **Permissions:** Nothing runs as root, the file system is read-only, and all extra Linux permissions are
   dropped. The database container is the exception; it uses the standard Postgres image, which starts as root.
2. **Internet access:** No pod can open a connection to the internet in the setup without a model. The release
   exercise first reaches the database, to prove that its own test works, then tries the internet and expects to
   fail. With models, only the jobs that download them may.
3. **Downloads:** The image the app is built on and the model server are pinned by their digest, and both model
   files are checked against known hashes before they are used.
4. **Secrets:** Passwords and signing keys are not in the files; they are made at random when the cluster is set
   up.

### How a release is judged

`deploy/release.sh <new> <old>` starts one copy of the new version next to the three old ones, so it gets about
a quarter of the customers. Once each version has answered 30 messages, the new one is compared with the old one
over the same minutes, on replies from fixed rules, sentences dropped by the fact check, unhelpful ratings, time
until a reply starts, and the mix of things customers seem to ask for. If any is clearly worse, or there is too
little traffic to tell, the old version stays. If it passes, all copies of the API and then the two web pages
move to the new version.

`deploy/try_release.sh` tests this on a throwaway cluster, and CI is set up to do so on every push. Four
scripted customers keep chatting while two versions are released.

| Version | What happened |
|---------|---------------|
| Same code, new name | judged after 33 replies, "no worse than the old version", now serves everyone |
| Search recognition broken on purpose | caught after 30 replies, because customers suddenly seemed to ask for other things; removed |
| What customers noticed | 804 messages, 0 failed |

The broken version returned no errors and was as fast as ever, so checking only for errors and speed would have
released it.

### What the exercise found

1. **An image that did not start:** A new data file had been added to the app and not to the image. All unit
   tests passed, since they run from the source folder.
2. **A good version rolled back:** This cluster has no model, so every reply comes from fixed rules, in the old
   version and the new one alike. The check compared the new version with a fixed limit meant for the alarm
   instead of with the old version. It now uses the old version's own rate, and a test covers it.
3. **A test that could not fail:** The exercise used to accept any rollback of the broken version. When it was
   made to ask for the right reason, the next run failed, because the customers had left before the broken
   version had 30 replies. They now stay for seven minutes instead of four.

### Why there is no hosted copy

The app with its models needs about 4 CPU cores and several gigabytes of memory. These are the free options as
their own pages describe them in December 2026.

| Host | Free tier | Enough? |
|------|-----------|---------|
| [Hugging Face Spaces](https://huggingface.co/docs/hub/en/spaces-overview) | static pages; a Space that runs a container needs a paid plan to create | no |
| [Render](https://render.com/docs/free) | 512 MB of memory, sleeps after 15 minutes, database expires after 30 days | no model, and it forgets its customers |
| [GitHub Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits) | static pages up to 1 GB | for the results, not the app |

A hosted demo would therefore need somebody's paid account or their own machine, and the rule for this project
is that it uses neither. [GitHub's standard
runners](https://docs.github.com/en/billing/concepts/product-billing/github-actions) are free for public
repositories, which is what the tests and the release exercise run on.

### Limits

- The setup with both models was tried once by hand on a single node. It fetched the models, answered, and took
  a booking, and the model pods could not reach the internet. CI does not repeat that.
- The exercise runs on one machine, without a model, and for a few minutes. It shows that the steps work, not
  how much traffic they can take.
- Old and new versions share one database during a release, so a change to its tables must keep working for the
  old version. The third migration renames a column and does not; it would have needed a pause.
- The database is a single copy without backups. Losing its volume loses the accounts and bookings.
- There is no TLS and no rate limit. Both belong in whatever is put in front of the app.

The raw output is in `experiments/results/release-exercise.txt`.
