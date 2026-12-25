"""Light console entry for help and version probes."""
import sys

_HELP = "usage: adovo [-h] [--version] [--workspace WORKSPACE]\n             {demo,serve,probe-url,import,report,status,next,channels,playbook,strategy,ops,connector,mandate,audit,project-angles,sync,plan,check-match,stage,activate,guard,reconcile,fatigue,rebalance,apply-rebalance,multi-market,geo-lift,margin-guard,approve,export-offline,export-vidovo,export-family,export-proof,pilot,creative}\n             ...\n\nAdovo v2.1.0 PACE CLI: cross-border paid acquisition & storefront conversion\nverification.\n\npositional arguments:\n  {demo,serve,probe-url,import,report,status,next,channels,playbook,strategy,ops,connector,mandate,audit,project-angles,sync,plan,check-match,stage,activate,guard,reconcile,fatigue,rebalance,apply-rebalance,multi-market,geo-lift,margin-guard,approve,export-offline,export-vidovo,export-family,export-proof,pilot,creative}\n    demo                Run zero-network v1.0 cross-border Shopify +\n                        Meta/Google/TikTok demo\n    serve               Launch local interactive browser console (default\n                        http://127.0.0.1:8787)\n    probe-url           Live HTTP probe for storefront redirects, UTM\n                        survival, SKU stockout & price\n    import              Import CN/global ad reports + storefront +\n                        Stripe/PayPal CSVs and run bleed audit\n    report              Render Executive HTML Profitability & Bleed Audit\n                        Report\n    status              Read workspace status, family task projection, and\n                        event chain health\n    next                Return deterministic next action for host agent\n    channels            List CN and global paid-media channels and execution\n                        modes\n    playbook            Read the objective-specific paid-media playbook for\n                        one channel\n    strategy            Build budget-aware channel strategies or compare three\n                        portfolio scenarios\n    ops                 Run extended strategy, execution, outcome, learning\n                        and L3 operations\n    connector           Run a read-only platform API query (credentials from\n                        environment)\n    mandate             Draft, issue token, or human-sign capital Mandate\n    audit               Run 4-dimension cross-border Signal & Storefront Bleed\n                        Audit\n    project-angles      Project angles read-only from Askovo product-\n                        reasoning.json\n    sync                Check Askovo reasoning SHA-256 and propagate\n                        STALE_UPSTREAM\n    plan                Compile 4-axis orthogonal ExperimentPlan IR\n    check-match         Verify storefront PDP/Lander stockout, price, promise\n                        & compliance\n    stage               Idempotently stage verified arms as PAUSED with\n                        readback verification\n    activate            Activate a PAUSED staged ad set with verified RBAC\n                        approval_id\n    guard               Run circuit-breaker tick against live spend, live\n                        storefront probe & alerts\n    reconcile           Reconcile 3-tier attribution ledger (NC-CAC, NC-ROAS,\n                        POAS, MER)\n    fatigue             Evaluate creative fatigue, dark-funnel survey\n                        calibration & rotation actions\n    rebalance           Compute cross-channel verified-POAS budget rebalance\n    apply-rebalance     Apply pending cross-channel rebalance with verified\n                        RBAC approval\n    multi-market        Consolidate multi-country storefronts under locked FX\n                        table\n    geo-lift            Evaluate Difference-in-Differences Geo-Holdout\n                        incrementality\n    margin-guard        Check OVO internal >=70% gross margin & human-hour\n                        guard\n    approve             Record multi-role RBAC approval\n    export-offline      Export offline media-buyer upload pack (JSON or\n                        platform CSV)\n    export-vidovo       Export adovo.video-brief/1 multi-aspect cut brief for\n                        Vidovo\n    export-family       Export Verovo CPAO, Askovo feedback, Folovo lander\n                        briefs & Growovo sync\n    export-proof        Export OVO Lab ovo.proof/1 financial proof bundle\n    pilot               v2.0 80-point AI Media Buyer Boss 5-Step Walkthrough\n                        (WeChat MP & more)\n    creative            4-layer Multimodal Creative Intelligence (rubric,\n                        review, DNA anti-collapse, funnel diagnosis,\n                        leaderboard)\n\noptional arguments:\n  -h, --help            show this help message and exit\n  --version             show program's version number and exit\n  --workspace WORKSPACE\n                        Workspace directory (defaults to ADOVO_HOME or\n                        ./.adovo)\n"
def _resolve_version() -> str:
    try:
        from importlib.metadata import version as _pv
        return _pv("adovo")
    except Exception:
        from adovo import __version__ as _v
        return _v

_VERSION = "adovo " + _resolve_version() + "\n"


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args in (["--help"], ["-h"]):
        print(_HELP, end="")
        return 0
    if args == ["--version"]:
        print(_VERSION, end="")
        return 0
    from adovo import cli as full_cli
    return full_cli.main(args)


if __name__ == "__main__":
    raise SystemExit(main())
