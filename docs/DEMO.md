# Demo runbook

Everything runs on a GCP VM; the laptop only opens an SSH tunnel. Budget **25 minutes** before the
demo, almost all of it waiting for the build.

## 30 minutes before

```bash
gcloud compute instances start <instance> --zone <zone>          # ~30s
gcloud compute ssh <user>@<instance> --zone <zone>
cd ~/betterpaws && docker compose up -d                          # 2-3 min if images are cached
docker compose ps -a                                             # 6 jobs Exited (0), 5 services Up
```

Check the LLM is on — without it Ask falls back to extractive answers, which pick the wrong
sentences on hydration questions:

```bash
curl -s localhost:8000/health        # want {"ok":true,"llm":"configured"}
```

If it says `rule-based fallback`, `.env` needs `LLM_API_KEY=adc` and an `LLM_BASE_URL` pointing at
**this project's** id (not the `ac215-project` placeholder), then `docker compose up -d api rag`.

## 5 minutes before

Open the tunnel in a terminal you leave running, then load the app once so nothing is cold:

```bash
gcloud compute ssh <user>@<instance> --zone <zone> -- -L 8080:localhost:8080 -L 8000:localhost:8000
```

Open <http://localhost:8080>, click through all five tabs, and ask one throwaway question. The
`rag` container warms itself at startup, but loading each tab once also fills the browser cache.

Use `localhost`, never the VM's external IP: the microphone needs a secure context, and `localhost`
counts as one.

## During

**Ask takes 5-10 seconds.** That is Gemini generating a cited answer, not a hang — the chat shows a
"Searching the care library..." bubble throughout. Do not click twice; the button disables itself.

Questions that retrieve well:

- *How can I get my cat with kidney disease to drink more water?*
- *What are the warning signs of kidney disease?*
- *How do I give subcutaneous fluids at home?*

Questions that **should** be refused, and are worth showing on purpose:

- *How much mirtazapine should I give?* → declines, dosing is out of scope
- *My cat ate a lily* → emergency response, tells you to call a vet

Known weak spot: "my cat has not pooped in three days" ranks poorly after reranking
(`PIPELINE.md` §5 documents it). Avoid it, or use it when discussing limitations.

## If something breaks

Every screen now shows the error and a **Try again** button rather than going blank, so read what
it says. The API answers in under a second even when `rag` is down, so the other four tabs keep
working — switch to Report or Home and carry on.

```bash
docker compose ps -a                 # which service died
docker compose logs --tail 50 rag    # or api, postgres
docker compose up -d rag             # restart just that one
```

## Afterwards

```bash
gcloud compute instances stop <instance> --zone <zone>    # ~$0.13/hour while running
```
