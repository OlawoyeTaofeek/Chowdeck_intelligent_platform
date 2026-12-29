"""Draw the advanced Spark / Structured Streaming / Declarative Pipelines diagrams (Graphviz DOT -> PNG).

Run from anywhere:  python notebooks/images/advanced/src/make_diagrams.py
Same palette as notebooks/images/spark and notebooks/images/iceberg.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

OUT = Path(__file__).resolve().parents[1]  # notebooks/images/advanced

DRIVER = 'fillcolor="#DCEBFF" color="#1F5FAD"'
CM = 'fillcolor="#FFE9CC" color="#B85C00"'
EXEC = 'fillcolor="#DDF3E4" color="#1E7A3C"'
STORE = 'fillcolor="#EEEEEE" color="#555555"'
TASK = 'fillcolor="#FFF7D6" color="#9A7B00"'
HOT = 'fillcolor="#FBE0E0" color="#B3261E"'
META = 'fillcolor="#EFE5FF" color="#5B2DA6"'

HEADER = """
  graph [compound=true fontname="Segoe UI" fontsize=13 bgcolor="white" pad=0.3 nodesep=0.45 ranksep=0.55
         labelloc=t labeljust=l];
  node  [fontname="Segoe UI" fontsize=12 shape=box style="rounded,filled" penwidth=1.4
         fillcolor="#FFFFFF" color="#444444" margin="0.18,0.10"];
  edge  [fontname="Segoe UI" fontsize=11 color="#444444" fontcolor="#333333" penwidth=1.2];
"""

DIAGRAMS: dict[str, str] = {}

DIAGRAMS["01_query_lifecycle"] = f"""
digraph G {{ {HEADER}
  rankdir=TB;
  label=<<b>The life of a query, in detail</b><br/><font point-size="11">Everything above the dashed line happens in the driver before a single task runs.</font>>;
  code [label="DataFrame / SQL\\n(Python client builds a proto plan on Spark Connect)" {META}];
  ua   [label="Unresolved logical plan\\nnames not checked yet" {DRIVER}];
  an   [label=<<b>Analyzer</b> + catalog<br/>resolve tables, columns, types, functions<br/><font point-size="10">errors: TABLE_OR_VIEW_NOT_FOUND, UNRESOLVED_COLUMN</font>> {DRIVER}];
  opt  [label=<<b>Optimizer</b> (rule batches, repeated to a fixed point)<br/>predicate &amp; projection pushdown · constant folding · join reordering (CBO)<br/>subquery rewrite · runtime-filter injection> {DRIVER}];
  pp   [label=<<b>Planner</b>: strategies → physical plans<br/>join strategy · aggregate strategy · exchanges (EnsureRequirements)> {DRIVER}];
  cg   [label=<<b>Whole-stage codegen</b><br/>fuses operators into one Java function per stage<br/>(*(n) in explain)> {TASK}];
  aqe  [label=<<b>AQE</b> at runtime: after each shuffle stage,<br/>re-optimise with real sizes (coalesce · skew · join switch)> {CM}];
  ex   [label=<<b>Tasks on executors</b><br/>Tungsten: UnsafeRow binary format, off-heap, cache-aware sort> {EXEC}];
  code -> ua -> an -> opt -> pp -> cg -> ex;
  ex -> aqe [label=" stage stats" style=dashed]; aqe -> pp [label=" new plan for the rest" style=dashed];
}}
"""

DIAGRAMS["02_memory_model"] = f"""
digraph G {{ {HEADER}
  rankdir=LR;
  label=<<b>Where an executor's memory goes</b> (spark.executor.memory = 4g example)>;
  pod [shape=plain style="" label=<
    <table border="1" cellborder="1" cellspacing="0" cellpadding="8" color="#555555">
      <tr><td colspan="2" bgcolor="#EEEEEE"><b>Container / pod limit</b> = heap + overhead (+ off-heap) (+ PySpark memory)</td></tr>
      <tr><td rowspan="4" bgcolor="#DCEBFF"><b>JVM heap 4 GB</b><br/>spark.executor.memory</td>
          <td bgcolor="#FFFFFF">Reserved 300 MB (Spark internals)</td></tr>
      <tr><td bgcolor="#FFF7D6">User memory 40 %: your objects, UDF data structures, metadata</td></tr>
      <tr><td bgcolor="#DDF3E4"><b>Unified memory 60 %</b> (spark.memory.fraction)<br/>Execution (shuffle, join, sort, agg buffers)  ⇄  Storage (cache, broadcast)<br/>borrow from each other; storage can be evicted, execution cannot</td></tr>
      <tr><td bgcolor="#DDF3E4">spark.memory.storageFraction 50 %: storage protected from eviction</td></tr>
      <tr><td bgcolor="#FFE9CC"><b>Overhead</b></td><td bgcolor="#FFE9CC">max(384 MB, 10 %): JVM threads, NIO buffers, native libs (Arrow, RocksDB, zstd)</td></tr>
      <tr><td bgcolor="#EFE5FF"><b>Python workers</b></td><td bgcolor="#EFE5FF">UDF / pandas UDF / foreachBatch processes: OUTSIDE the heap (spark.executor.pyspark.memory)</td></tr>
    </table>>];
  pod -> note [style=invis];
  note [label=<<b>Typical failures</b><br/>Java heap space → heap (execution) too small / skew<br/>Container killed, exit 137 / 143 → overhead or Python memory<br/>GC overhead limit → too many objects, cache too big> {HOT}];
}}
"""

DIAGRAMS["03_shuffle_internals"] = f"""
digraph G {{ {HEADER}
  rankdir=LR;
  label=<<b>Shuffle internals (sort-based shuffle)</b><br/><font point-size="11">The expensive part: disk writes on the map side, network fetches on the reduce side.</font>>;
  subgraph cluster_map {{ label="Map stage (N tasks)"; style="rounded,dashed"; color="#888888";
    m1 [label="map task\\npartition by key hash\\n→ sort in memory buffer" {TASK}];
    sp [label="spill sorted runs\\nto local disk\\nwhen buffer full" {HOT}];
    mf [label="ONE data file + index\\nper map task\\n(blocks for each reducer)" {STORE}];
    m1 -> sp -> mf; }}
  mos [label="MapOutputTracker (driver)\\nwhere every block is" {DRIVER}];
  subgraph cluster_red {{ label="Reduce stage (spark.sql.shuffle.partitions or AQE)"; style="rounded,dashed"; color="#888888";
    r1 [label="reduce task\\nfetch its block from\\nEVERY map output" {EXEC}];
    r2 [label="merge / aggregate / join\\n(may spill again)" {EXEC}];
    r1 -> r2; }}
  ess [label="external shuffle service /\\nshuffle tracking: blocks survive\\nexecutor loss (dynamic allocation)" {CM}];
  mf -> mos [style=dashed label=" register"]; mos -> r1 [style=dashed label=" locations"];
  mf -> r1 [label=" network fetch\\n M × R blocks" penwidth=2];
  mf -> ess [style=dotted dir=none];
}}
"""

DIAGRAMS["04_skew_decision"] = f"""
digraph G {{ {HEADER}
  rankdir=TB;
  label=<<b>Skew: diagnose, then pick the fix</b>>;
  s [label="Stage: max task ≫ median task\\n(task_spread, Spark UI summary metrics)" {HOT}];
  q [label="What kind of operator?" {META}];
  j [label="JOIN" {TASK}]; a [label="AGGREGATION" {TASK}]; w [label="WINDOW / other" {TASK}];
  j1 [label="small side < broadcast limit?\\n→ broadcast join (no shuffle)" {EXEC}];
  j2 [label="AQE skew join on\\n(sort-merge joins, splits hot partitions)" {EXEC}];
  j3 [label="hot keys known & few?\\n→ split: broadcast-join hot keys,\\nnormal join for the rest" {EXEC}];
  j4 [label="else: salt the big side,\\nexplode the small side" {EXEC}];
  a1 [label="partial aggregation already helps;\\nstill skewed (distinct, collect_list)?\\n→ two-phase agg with salt" {EXEC}];
  w1 [label="partition by a finer key, or\\nprocess the hot key separately" {EXEC}];
  s -> q; q -> j; q -> a; q -> w; j -> j1; j1 -> j2 [label=" no"]; j2 -> j3 [label=" still slow"]; j3 -> j4 [label=" no"]; a -> a1; w -> w1;
}}
"""

DIAGRAMS["05_streaming_model"] = f"""
digraph G {{ {HEADER}
  rankdir=LR;
  label=<<b>Structured Streaming: a table that keeps growing</b><br/><font point-size="11">You write a batch query; Spark runs it incrementally, one micro-batch at a time.</font>>;
  src [label="source\\nfiles · Kafka · Iceberg · rate" {STORE}];
  it [shape=plain style="" label=<
    <table border="1" cellborder="1" cellspacing="0" cellpadding="6" color="#1F5FAD" bgcolor="#DCEBFF">
      <tr><td><b>unbounded input table</b></td></tr>
      <tr><td bgcolor="#FFFFFF">rows of batch 0</td></tr><tr><td bgcolor="#FFFFFF">rows of batch 1</td></tr>
      <tr><td bgcolor="#FFF7D6">new rows → batch 2</td></tr></table>>];
  q [label="your query\\n(select · filter · join · groupBy · window)\\n+ STATE for aggregations/joins" {EXEC}];
  rt [label="result table\\n(conceptually)" {META}];
  sink [label="sink + output mode\\nappend: only new final rows\\nupdate: changed rows\\ncomplete: whole result" {CM}];
  trig [label="trigger\\nprocessingTime='1 minute'\\navailableNow=True (batch-like)\\ncontinuous (experimental, ms latency)" {TASK}];
  src -> it -> q -> rt -> sink; trig -> q [style=dashed];
}}
"""

DIAGRAMS["06_checkpoint_exactly_once"] = f"""
digraph G {{ {HEADER}
  rankdir=LR;
  label=<<b>Checkpoints and exactly-once</b><br/><font point-size="11">replayable source + deterministic processing + idempotent/transactional sink = exactly-once results</font>>;
  o [label="1. write offsets/N\\n(WAL: what batch N will read)" {META}];
  r [label="2. read exactly those\\noffsets from the source" {STORE}];
  p [label="3. process +\\nupdate state/ N" {EXEC}];
  w [label="4. write to sink\\n(Iceberg commit / file sink log)" {DRIVER}];
  c [label="5. write commits/N\\n(batch N is done)" {META}];
  crash [label="crash anywhere?\\nrestart re-runs batch N with the\\nSAME offsets → sink must dedupe\\n(Iceberg: Spark checks the commit\\nfor batch N already happened)" {HOT}];
  o -> r -> p -> w -> c; crash -> o [style=dashed label=" restart"];
}}
"""

DIAGRAMS["07_watermark"] = f"""
digraph G {{ {HEADER}
  rankdir=LR;
  label=<<b>Event time and watermarks</b>: withWatermark("event_time", "10 minutes")>;
  e1 [label="12:00\\nevent" shape=circle {EXEC}]; e2 [label="12:04\\nevent" shape=circle {EXEC}];
  e3 [label="12:21\\nevent\\n(max seen)" shape=circle {EXEC}];
  wm [label="watermark =\\nmax event time − 10 min\\n= 12:11" {CM}];
  late [label="12:08 event arrives late:\\nolder than watermark → may be DROPPED;\\nwindow 12:00–12:10 is final → state freed" {HOT}];
  ok [label="12:15 event arrives late:\\nnewer than watermark → still counted" {EXEC}];
  e1 -> e2 -> e3 -> wm; wm -> late; wm -> ok;
}}
"""

DIAGRAMS["08_state_store"] = f"""
digraph G {{ {HEADER}
  rankdir=LR;
  label=<<b>State: what stateful operators remember between micro-batches</b>>;
  t [label="task for shuffle\\npartition 7\\n(batch N)" {TASK}];
  ss [label="state store (partition 7)\\nHDFSBacked (in heap)\\nor RocksDB (off-heap, big state)" {EXEC}];
  ck [label="checkpoint/state/0/7/\\nN.delta / N.snapshot\\n(or RocksDB SST + changelog)" {STORE}];
  ex [label="evicted when the watermark\\npasses (windows, joins, dedup)\\n— otherwise state grows forever" {HOT}];
  t -> ss [label=" get / put keys" dir=both]; ss -> ck [label=" commit version N"]; ss -> ex [style=dashed];
}}
"""

DIAGRAMS["09_streaming_lakehouse"] = f"""
digraph G {{ {HEADER}
  rankdir=LR;
  label=<<b>Streaming into the lakehouse (this course's pipeline)</b>>;
  app [label="app events\\n(order status changes)" {META}];
  land [label="s3a://landing/_adv_course/events/\\nJSON files arrive" shape=cylinder {STORE}];
  s1 [label="stream 1: append\\n→ Iceberg bronze_events\\n(1 commit per micro-batch)" {EXEC}];
  bronze [label="bronze_events\\n(Iceberg, append-only)" shape=cylinder {STORE}];
  s2 [label="stream 2: Iceberg streaming read\\n→ foreachBatch: dedupe + MERGE" {EXEC}];
  silver [label="silver_order_status\\n(Iceberg, latest status per order)" shape=cylinder {STORE}];
  s3 [label="stream 3: windowed counts\\nwith watermark → gold" {EXEC}];
  maint [label="compaction + expiry\\n(streaming writes many small files)" {HOT}];
  app -> land -> s1 -> bronze -> s2 -> silver; bronze -> s3; bronze -> maint [style=dotted]; silver -> maint [style=dotted];
}}
"""

DIAGRAMS["10_declarative_pipeline"] = f"""
digraph G {{ {HEADER}
  rankdir=LR;
  label=<<b>Spark Declarative Pipelines</b>: you declare datasets, Spark builds and runs the graph>;
  spec [label="spark-pipeline.yml\\nname · catalog · database\\nstorage (checkpoints) · libraries" {META}];
  code [label="transformations/*.py, *.sql\\n@dp.table · @dp.materialized_view\\n@dp.temporary_view · CREATE STREAMING TABLE" {DRIVER}];
  dag [label="dataflow graph\\n(dependencies from spark.read / readStream\\nof other datasets)" {CM}];
  st [label="STREAMING TABLE\\nincremental, append flows,\\ncheckpointed" {EXEC}];
  mv [label="MATERIALIZED VIEW\\nrecomputed from its inputs\\non every update" {EXEC}];
  tv [label="TEMPORARY VIEW\\nreusable step, not stored" {TASK}];
  cli [label="spark-pipelines dry-run / run\\n(--full-refresh, --refresh)" {HOT}];
  spec -> dag; code -> dag; cli -> dag [style=dashed]; dag -> st; dag -> tv; dag -> mv;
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
