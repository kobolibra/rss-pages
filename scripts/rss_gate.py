"""Choose a daily full refresh, scoped recovery, or skip using verified deployment evidence."""
import datetime as dt
import json
import os
import subprocess
import re
from urllib.request import urlopen
from zoneinfo import ZoneInfo

FEEDS=("citadel_market_insights","barclays_weekly_insights")

def decide(event, same_day, run_id, artifact, health):
    if event=="push" and (not run_id or not artifact):
        raise RuntimeError("No intact production artifact; refusing a full rebuild for a targeted release")
    if event=="workflow_dispatch" or not run_id or (event=="schedule" and not same_day):
        return "full", list(FEEDS)
    valid=(isinstance(health,dict) and health.get("schema")==1 and str(health.get("run_id"))==str(run_id)
           and isinstance(health.get("sources"),dict))
    if event=="push" or not valid:
        pending=list(FEEDS)
    else:
        pending=[f for f in FEEDS if health["sources"].get(f,{}).get("state") not in ("updated","verified_unchanged")]
    if not pending:
        return "skip", []
    return ("retry" if artifact else "full"), pending

def deployment(jobs):
    """A targeted Pages upload does not satisfy the independent daily full refresh."""
    steps=[step for job in jobs for step in job.get("steps",[]) if step.get("conclusion")=="success"]
    timestamps=[s["completed_at"] for s in steps if s["name"]=="Deploy to GitHub Pages"]
    if not timestamps:return None,False
    full=any(s["name"]=="Build WebToRSS feeds (per-feed fallback to live copy)" for s in steps)
    return max(timestamps),full

def api(path):
    return json.loads(subprocess.check_output(["gh","api",path],text=True,timeout=20))

def main():
    repo = os.environ["GITHUB_REPOSITORY"]
    path = "repos/"+repo+"/actions"
    day=dt.datetime.now(ZoneInfo("Asia/Shanghai")).date()
    run_id=""; artifact=""; health={}; same_day=False
    runs=api(path+"/workflows/update-rss.yml/runs?branch=main&status=completed&per_page=75")["workflow_runs"]
    # A green 'skipped' run is not a deployment.
    for run in runs:
        if not run["id"] or run["conclusion"]!="success":continue
        jobs=api(f"{path}/runs/{run['id']}/jobs")["jobs"]
        stamp,full=deployment(jobs)
        if stamp is None:continue
        if not run_id:
            run_id=str(run["id"])
            artifacts=api(f"{path}/runs/{run_id}/artifacts")["artifacts"]
            artifact=next((str(a["id"]) for a in artifacts if a["name"]=="github-pages" and not a["expired"] and a["size_in_bytes"]>0),"")
        # Keep latest complete artifact as patch base, independently find today's FULL deployment.
        if dt.datetime.fromisoformat(stamp.replace("Z","+00:00")).astimezone(ZoneInfo("Asia/Shanghai")).date()!=day:
            break
        if full:
            same_day=True
            break
    if run_id:
        user,name=repo.split("/")
        try:
            with urlopen(f"https://{user}.github.io/{name}/source-health.json?deployment={run_id}",timeout=12) as r:
                health=json.load(r)
        except Exception as exc:
            print("Previous source health unavailable:",exc)
    mode,feeds=decide(os.environ["GITHUB_EVENT_NAME"],same_day,run_id,artifact,health)
    # GitHub-issued numeric IDs only cross job boundaries.
    if any(x and not re.fullmatch(r"[0-9]+",x) for x in (run_id,artifact)):
        raise ValueError("invalid workflow metadata")
    with open(os.environ["GITHUB_OUTPUT"],"a") as out:
        for key,val in dict(mode=mode, feeds=" ".join(feeds), artifact=artifact, prior=run_id).items():print(key+"="+val,file=out)
    with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as out:
        print(f"Mode: **{mode}**. Last deployed run: {run_id or 'none'}. Sources: {', '.join(feeds) or 'none'}.",file=out)

if __name__=="__main__": main()

