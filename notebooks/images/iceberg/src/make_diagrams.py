"""Draw the Iceberg course diagrams (Graphviz DOT -> PNG).

Run from anywhere:  python notebooks/images/iceberg/src/make_diagrams.py
Needs the Graphviz `dot` program on PATH (https://graphviz.org/download/).
Same palette as the Spark course (notebooks/images/spark), so a colour means the same thing.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

OUT = Path(__file__).resolve().parents[1]  # notebooks/images/iceberg

ENGINE = 'fillcolor="#DCEBFF" color="#1F5FAD"'    # Spark, Trino, PyIceberg (compute)
CATALOG = 'fillcolor="#FFE9CC" color="#B85C00"'   # catalog / pointer
META = 'fillcolor="#EFE5FF" color="#5B2DA6"'      # metadata files
DATA = 'fillcolor="#DDF3E4" color="#1E7A3C"'      # data files
STORE = 'fillcolor="#EEEEEE" color="#555555"'     # object storage
NOTE = 'fillcolor="#FFF7D6" color="#9A7B00"'      # notes / tasks
HOT = 'fillcolor="#FBE0E0" color="#B3261E"'       # problems / deletes

HEADER = """
  graph [compound=true fontname="Segoe UI" fontsize=13 bgcolor="white" pad=0.3 nodesep=0.45 ranksep=0.6
         labelloc=t labeljust=l];
  node  [fontname="Segoe UI" fontsize=12 shape=box style="rounded,filled" penwidth=1.4
         fillcolor="#FFFFFF" color="#444444" margin="0.18,0.10"];
  edge  [fontname="Segoe UI" fontsize=11 color="#444444" fontcolor="#333333" penwidth=1.2];
"""

DIAGRAMS: dict[str, str] = {}

# ---------------------------------------------------------------------------
DIAGRAMS["01_hive_vs_iceberg"] = f"""
digraph G {{ {HEADER}
  rankdir=LR;
  label=<<b>Hive-style table vs Iceberg table</b><br/><font point-size="11">Hive: "the table is whatever files are in these folders". Iceberg: "the table is exactly the files listed in the current snapshot".</font>>;

  subgraph cluster_ice {{
    label=<<b>Iceberg (metadata = table)</b>>; style="rounded,filled"; fillcolor="#F3FBF5" color="#1E7A3C" fontcolor="#1E7A3C";
    iq [label="query: WHERE ordered_at >= '2026-11-01'" {ENGINE}];
    ic [label="catalog: pointer to\\ncurrent metadata.json" {CATALOG}];
    im [label="snapshot → manifests\\nfile list + min/max stats\\n(no LIST, files skipped by stats)" {META}];
    iff [label="only the files that can match\\n(committed atomically, never half)" {DATA}];
    iq -> ic -> im -> iff;
  }}
  subgraph cluster_hive {{
    label=<<b>Hive-style (folders = table)</b>>; style="rounded,filled"; {HOT} fontcolor="#B3261E";
    hq [label="query: WHERE order_date = '2026-11-01'" {ENGINE}];
    hms [label="metastore\\nknows only the folders" {CATALOG}];
    hl [label="LIST s3://.../order_date=2026-11-01/\\n(slow on S3, thousands of calls)" {HOT}];
    hf [label="part-0001.parquet\\npart-0002.parquet\\npart-0003.parquet ← half-written by a failed job?" {DATA}];
    hq -> hms -> hl -> hf;
  }}

}}
"""

# ---------------------------------------------------------------------------
DIAGRAMS["02_metadata_tree"] = f"""
digraph G {{ {HEADER}
  rankdir=TB; ranksep=0.5;
  label=<<b>Inside an Iceberg table: the metadata tree</b><br/><font point-size="11">Every write adds new files and moves ONE pointer. Nothing is ever edited in place.</font>>;

  cat [label=<<b>CATALOG</b> (Polaris REST)<br/>lakehouse.bronze.orders → metadata/00007-….metadata.json> {CATALOG}];
  mj  [label=<<b>metadata.json</b> (table metadata file)<br/>schemas · partition specs · sort orders · properties<br/>snapshots[] · refs (main, branches, tags) · current-snapshot-id> {META}];
  ml  [label=<<b>manifest list</b>  snap-&lt;id&gt;-….avro<br/>1 per snapshot: which manifests + partition ranges> {META}];
  m1  [label=<<b>manifest</b>  ….-m0.avro<br/>data files + per-column min/max/null counts> {META}];
  m2  [label=<<b>manifest</b>  ….-m1.avro<br/>delete files (position / equality / DV)> {META}];
  d1  [label="data file\\n.parquet" {DATA}];
  d2  [label="data file\\n.parquet" {DATA}];
  d3  [label="data file\\n.parquet" {DATA}];
  x1  [label="delete file\\n.parquet / .puffin" {HOT}];

  cat -> mj [label=" points to (atomic swap on commit)"];
  mj -> ml [label=" current snapshot"];
  ml -> m1; ml -> m2;
  m1 -> d1; m1 -> d2; m1 -> d3;
  m2 -> x1;

  l1 [label="catalog layer" shape=plaintext style="" fontcolor="#B85C00"];
  l2 [label="metadata layer\\n(in object storage)" shape=plaintext style="" fontcolor="#5B2DA6"];
  l3 [label="data layer\\n(in object storage)" shape=plaintext style="" fontcolor="#1E7A3C"];
  {{rank=same; cat; l1}}
  {{rank=same; ml; l2}}
  {{rank=same; d1; l3}}
}}
"""

# ---------------------------------------------------------------------------
DIAGRAMS["03_commit_protocol"] = f"""
digraph G {{ {HEADER}
  rankdir=LR;
  label=<<b>How a commit works: optimistic concurrency</b><br/><font point-size="11">Writers never lock. They write files, then try to swap the pointer. The catalog accepts only ONE swap from a given base.</font>>;

  a1 [label="Writer A reads\\nmetadata v5" {ENGINE}];
  a2 [label="A writes new data files\\n+ manifests (invisible)" {DATA}];
  a3 [label="A: swap v5 → v6\\n✔ accepted" {DATA}];
  b1 [label="Writer B reads\\nmetadata v5" {ENGINE}];
  b2 [label="B writes its files\\n(invisible)" {DATA}];
  b3 [label="B: swap v5 → v6\\n✘ rejected (base is now v6)" {HOT}];
  b4 [label="B refreshes to v6,\\nre-checks conflicts" {NOTE}];
  b5 [label="no conflict (e.g. appends):\\nretry swap v6 → v7 ✔" {DATA}];
  b6 [label="real conflict (same rows/files\\nchanged): ValidationException ✘" {HOT}];
  cat [label="catalog pointer\\n(compare-and-swap)" {CATALOG}];

  a1 -> a2 -> a3; b1 -> b2 -> b3 -> b4; b4 -> b5; b4 -> b6;
  a3 -> cat [style=dashed]; b3 -> cat [style=dashed]; b5 -> cat [style=dashed];
}}
"""

# ---------------------------------------------------------------------------
DIAGRAMS["04_catalog_landscape"] = f"""
digraph G {{ {HEADER}
  rankdir=LR;
  label=<<b>One table, many engines: the catalog is the contract</b><br/><font point-size="11">Your local setup (bottom) has the same shape as the AWS target (top).</font>>;

  subgraph cluster_local {{
    label=<<b>Local (this project)</b>>; style="rounded,dashed"; color="#888888";
    sp [label="Spark 4.1\\n(Connect + jobs)" {ENGINE}];
    tr [label="Trino 484" {ENGINE}];
    py [label="PyIceberg\\n(Python, no JVM)" {ENGINE}];
    po [label="Apache Polaris\\nIceberg REST catalog\\n(state in Postgres)" {CATALOG}];
    mi [label="MinIO\\ns3://lakehouse/iceberg/…" shape=cylinder {STORE}];
    sp -> po; tr -> po; py -> po;
    sp -> mi [style=dashed label=" data files"]; tr -> mi [style=dashed]; py -> mi [style=dashed];
  }}

  subgraph cluster_aws {{
    label=<<b>AWS (later in the project)</b>>; style="rounded,dashed"; color="#888888";
    emr [label="Spark on EMR / Glue jobs" {ENGINE}];
    ath [label="Athena / Trino / Snowflake" {ENGINE}];
    cat [label="Glue Data Catalog  or  S3 Tables\\nor Polaris / Snowflake Open Catalog\\n(REST endpoint)" {CATALOG}];
    s3 [label="Amazon S3\\n(IAM, KMS, lifecycle rules)" shape=cylinder {STORE}];
    emr -> cat; ath -> cat;
    emr -> s3 [style=dashed]; ath -> s3 [style=dashed];
  }}
}}
"""

# ---------------------------------------------------------------------------
DIAGRAMS["05_hidden_partitioning"] = f"""
digraph G {{ {HEADER}
  rankdir=LR;
  label=<<b>Hidden partitioning</b><br/><font point-size="11">You filter on the real column. Iceberg knows the transform and prunes for you.</font>>;

  q [label="WHERE ordered_at >= '2026-11-03 10:00'\\n  AND ordered_at <  '2026-11-04'" {ENGINE}];
  spec [label=<<b>partition spec</b><br/>days(ordered_at)<br/>bucket(8, restaurant_id)> {META}];
  t [label="Iceberg applies the transform\\nto the predicate:\\nordered_at_day = 2026-11-03" {NOTE}];
  p1 [label="ordered_at_day=2026-11-02  ✘ skipped" {STORE}];
  p2 [label="ordered_at_day=2026-11-03  ✔ read" {DATA}];
  p3 [label="ordered_at_day=2026-11-04  ✘ skipped" {STORE}];
  hive [label=<<b>Hive way</b>: you must add a column order_date<br/>AND remember to filter on it.<br/>Filter only on ordered_at → full scan.> {HOT}];
  q -> t; spec -> t; t -> p1 [style=dashed]; t -> p2; t -> p3 [style=dashed];
}}
"""

# ---------------------------------------------------------------------------
DIAGRAMS["06_cow_vs_mor"] = f"""
digraph G {{ {HEADER}
  rankdir=TB; newrank=true;
  label=<<b>Row-level changes: Copy-on-Write vs Merge-on-Read</b><br/><font point-size="11">UPDATE 1 row in a 1-million-row file.</font>>;

  subgraph cluster_cow {{
    label=<<b>Copy-on-Write</b> (default)>; style="rounded,filled"; fillcolor="#F7F7F7" color="#888888";
    c0 [label="file A\\n1,000,000 rows" {DATA}];
    c1 [label="REWRITE file A → file A'\\n999,999 old rows + 1 new row" {HOT}];
    c2 [label="reads: just read A'\\n(fast)" {DATA}];
    c0 -> c1 [label=" write: slow, big"]; c1 -> c2;
  }}
  subgraph cluster_mor {{
    label=<<b>Merge-on-Read</b>>; style="rounded,filled"; fillcolor="#F7F7F7" color="#888888";
    m0 [label="file A\\n1,000,000 rows (kept)" {DATA}];
    m1 [label="delete file: (A, row 42)\\n+ new data file: 1 row" {NOTE}];
    m2 [label="reads: A minus deletes + new file\\n(slower until compaction)" {HOT}];
    m0 -> m1 [label=" write: fast, tiny"]; m1 -> m2;
  }}
  rule [label=<<b>Rule of thumb</b><br/>few big batch updates, read-heavy → COW<br/>frequent small updates / CDC / streaming → MOR + regular compaction> {META}];
  {{rank=same; c0; c1; c2}}
  {{rank=same; m0; m1; m2}}
  c0 -> m0 [style=invis]; m0 -> rule [style=invis];
}}
"""

# ---------------------------------------------------------------------------
DIAGRAMS["07_delete_files"] = f"""
digraph G {{ {HEADER}
  rankdir=TB;
  label=<<b>Three kinds of delete files</b>>;

  pos [label=<<b>Position delete</b> (v2)<br/>"file A, row 17" · "file A, row 942"<br/>written by Spark MOR<br/><font point-size="10">cheap to apply, writer must know positions</font>> {NOTE}];
  eq  [label=<<b>Equality delete</b> (v2)<br/>"order_id = 1001"<br/>written by Flink / streaming CDC<br/><font point-size="10">cheap to write, EXPENSIVE to read: compare every row</font>> {HOT}];
  dv  [label=<<b>Deletion vector</b> (v3)<br/>bitmap of deleted rows per data file, in a .puffin file<br/>at most ONE per data file<br/><font point-size="10">replaces position deletes: smaller, faster</font>> {DATA}];
  fix [label="All three are cleaned up the same way:\\ncompaction (rewrite_data_files / rewrite_position_delete_files)" {META}];
  pos -> fix; eq -> fix; dv -> fix;
}}
"""

# ---------------------------------------------------------------------------
DIAGRAMS["08_branches_wap"] = f"""
digraph G {{ {HEADER}
  rankdir=LR;
  label=<<b>Snapshots, branches, tags and Write-Audit-Publish</b><br/><font point-size="11">Readers of main never see unaudited data.</font>>;

  s1 [label="S1" shape=circle {DATA}];
  s2 [label="S2" shape=circle {DATA}];
  s3 [label="S3" shape=circle {DATA}];
  a1 [label="S4\\nnew batch" shape=circle {NOTE}];
  main [label="main\\n(what dashboards read)" shape=note {CATALOG}];
  tag [label="tag: month_end_2026_11\\n(kept for audit)" shape=note {META}];
  br [label="branch: audit\\n(WRITE here)" shape=note {CATALOG}];
  chk [label="AUDIT on the branch\\nrow counts · nulls · duplicates" {NOTE}];
  pub [label="PUBLISH\\nfast_forward(main → audit)" {DATA}];
  bad [label="checks fail:\\ndrop branch, main untouched" {HOT}];

  s1 -> s2 -> s3; s3 -> a1 [label=" 1. write"];
  main -> s3 [style=dashed]; tag -> s2 [style=dashed]; br -> a1 [style=dashed];
  a1 -> chk [label=" 2. audit"]; chk -> pub [label=" pass"]; chk -> bad [label=" fail"];
}}
"""

# ---------------------------------------------------------------------------
DIAGRAMS["09_maintenance"] = f"""
digraph G {{ {HEADER}
  rankdir=LR;
  label=<<b>Table maintenance: what each procedure removes</b><br/><font point-size="11">Run in this order on a schedule (e.g. nightly / weekly), never in the hot path.</font>>;

  w [label="writers keep adding\\nsmall files, delete files,\\nsnapshots, manifests" {ENGINE}];
  r1 [label=<<b>1. rewrite_data_files</b><br/>small files → big files<br/>applies delete files<br/>optional sort / z-order> {DATA}];
  r2 [label=<<b>2. rewrite_position_delete_files</b><br/>tidy remaining deletes> {DATA}];
  r3 [label=<<b>3. expire_snapshots</b><br/>forget old snapshots<br/>→ their unreferenced files deleted> {HOT}];
  r4 [label=<<b>4. remove_orphan_files</b><br/>files no snapshot knows<br/>(failed jobs) · older than 3 days> {HOT}];
  r5 [label=<<b>5. rewrite_manifests</b><br/>fewer, well-clustered manifests<br/>→ faster planning> {META}];
  w -> r1 -> r2 -> r3 -> r4 -> r5;
}}
"""

# ---------------------------------------------------------------------------
DIAGRAMS["10_partition_evolution"] = f"""
digraph G {{ {HEADER}
  rankdir=LR;
  label=<<b>Partition evolution: change the layout without rewriting data</b>>;

  old [label=<<b>spec 0</b>: days(ordered_at)<br/>files written Sept–Nov<br/>(stay as they are)> {DATA}];
  ch  [label="ALTER TABLE … REPLACE PARTITION FIELD\\ndays(ordered_at) WITH months(ordered_at)\\n(metadata-only, instant)" {NOTE}];
  new [label=<<b>spec 1</b>: months(ordered_at)<br/>files written from now on> {DATA}];
  q   [label="one query reads both:\\nIceberg plans each file\\nwith ITS OWN spec" {ENGINE}];
  old -> ch -> new; old -> q [style=dashed]; new -> q [style=dashed];
}}
"""

# ---------------------------------------------------------------------------
DIAGRAMS["11_file_pruning"] = f"""
digraph G {{ {HEADER}
  rankdir=TB;
  label=<<b>Why sorting matters: min/max pruning</b><br/><font point-size="11">WHERE restaurant_id = 7. Iceberg reads a file only if 7 is between its min and max.</font>>;

  subgraph cluster_rand {{
    label=<<b>Unsorted</b>: every file holds every restaurant>; style="rounded,filled"; {HOT};
    r1 [label="file 1\\nmin 0 · max 99" {DATA}]; r2 [label="file 2\\nmin 0 · max 99" {DATA}];
    r3 [label="file 3\\nmin 0 · max 99" {DATA}]; r4 [label="file 4\\nmin 0 · max 99" {DATA}];
    rr [label="read 4 of 4 files" {HOT}];
    r1 -> rr; r2 -> rr; r3 -> rr; r4 -> rr;
  }}
  subgraph cluster_sorted {{
    label=<<b>Sorted by restaurant_id</b>: tight ranges>; style="rounded,filled"; fillcolor="#F3FBF5" color="#1E7A3C";
    s1 [label="file 1\\nmin 0 · max 8" {DATA}]; s2 [label="file 2\\nmin 9 · max 16" {STORE}];
    s3 [label="file 3\\nmin 17 · max 24" {STORE}]; s4 [label="file 4\\nmin 25 · max 33" {STORE}];
    sr [label="read 1 of 4 files" {DATA}];
    s1 -> sr;
  }}
}}
"""

# ---------------------------------------------------------------------------
DIAGRAMS["12_aws_production"] = f"""
digraph G {{ {HEADER}
  rankdir=LR;
  label=<<b>Production lakehouse on AWS (target architecture)</b>>;

  src [label="Postgres (app)\\n→ dlt / CDC" {ENGINE}];
  land [label="S3 landing/\\n(raw Parquet, lifecycle 30 d)" shape=cylinder {STORE}];
  air [label="Airflow (MWAA)\\nschedules jobs + maintenance" {NOTE}];
  emr [label="Spark (EMR Serverless / Glue)\\nbronze → silver (MERGE, WAP)" {ENGINE}];
  cat [label="Catalog: Glue / S3 Tables / Polaris\\nIAM + Lake Formation grants" {CATALOG}];
  lake [label="S3 lakehouse/\\nIceberg tables (SSE-KMS)\\nbronze · silver · gold" shape=cylinder {STORE}];
  dbt [label="dbt on Trino / Athena / Snowflake\\ngold marts" {ENGINE}];
  bi [label="Metabase · ML · AI agents" {META}];
  mon [label="monitoring: snapshot summaries,\\nfiles metadata tables → alerts" {HOT}];

  src -> land -> emr -> lake; air -> emr [style=dashed]; emr -> cat [style=dashed];
  lake -> dbt -> bi; dbt -> cat [style=dashed]; lake -> mon [style=dotted];
}}
"""

# ---------------------------------------------------------------------------
DIAGRAMS["13_incremental_job"] = f"""
digraph G {{ {HEADER}
  rankdir=LR;
  label=<<b>The production job of Part 17: incremental, audited, idempotent</b>>;

  wm [label="1. read watermark\\nfrom silver's last\\nsnapshot summary" {META}];
  ex [label="2. extract bronze rows\\nupdated_at > watermark\\n(dedupe: latest per order)" {ENGINE}];
  br [label="3. create branch\\naudit_&lt;run_id&gt;" {CATALOG}];
  mg [label="4. MERGE into the branch\\n(+ new watermark in\\nsnapshot summary)" {DATA}];
  va [label="5. validate the branch\\nkeys · nulls · counts" {NOTE}];
  pb [label="6. fast_forward main\\ndrop branch" {DATA}];
  fail [label="fail: drop branch,\\nmain unchanged, exit 1" {HOT}];
  wm -> ex -> br -> mg -> va -> pb; va -> fail [label=" bad"];
}}
"""


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for name, dot in DIAGRAMS.items():
        png = OUT / f"{name}.png"
        subprocess.run(["dot", "-Tpng", "-Gdpi=130", "-o", str(png)], input=dot.encode("utf-8"), check=True)
        print("wrote", png.relative_to(OUT.parents[1]))


if __name__ == "__main__":
    main()
