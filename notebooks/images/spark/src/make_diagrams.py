"""Draw the Spark course diagrams (Graphviz DOT -> PNG).

Run from anywhere:  python notebooks/images/spark/src/make_diagrams.py
Needs the Graphviz `dot` program on PATH (https://graphviz.org/download/).
Edit a diagram here, re-run, and the PNG next to the notebook is replaced.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

OUT = Path(__file__).resolve().parents[1]  # notebooks/images/spark

# One palette for every diagram, so a colour always means the same thing.
DRIVER = 'fillcolor="#DCEBFF" color="#1F5FAD"'
CM = 'fillcolor="#FFE9CC" color="#B85C00"'
EXEC = 'fillcolor="#DDF3E4" color="#1E7A3C"'
STORE = 'fillcolor="#EEEEEE" color="#555555"'
TASK = 'fillcolor="#FFF7D6" color="#9A7B00"'
HOT = 'fillcolor="#FBE0E0" color="#B3261E"'
CLIENT = 'fillcolor="#EFE5FF" color="#5B2DA6"'

HEADER = """
  graph [compound=true fontname="Segoe UI" fontsize=13 bgcolor="white" pad=0.3 nodesep=0.45 ranksep=0.6
         labelloc=t labeljust=l];
  node  [fontname="Segoe UI" fontsize=12 shape=box style="rounded,filled" penwidth=1.4
         fillcolor="#FFFFFF" color="#444444" margin="0.18,0.10"];
  edge  [fontname="Segoe UI" fontsize=11 color="#444444" fontcolor="#333333" penwidth=1.2];
"""


def bar(label: str, width: int, colour: str, text: str) -> str:
    """One row of a bar chart inside an HTML-like Graphviz table."""
    return (f'<tr><td align="right">{label}</td>'
            f'<td align="left" width="430"><table border="0" cellspacing="0" cellpadding="0"><tr>'
            f'<td width="{width}" height="20" fixedsize="true" bgcolor="{colour}"></td>'
            f'<td width="{430 - width}" height="20" fixedsize="true"></td></tr></table></td>'
            f'<td align="left">{text}</td></tr>')



def parts(*labels: str) -> str:
    """A column of partition boxes (a table keeps them in order); ports p0, p1, ..."""
    rows = "".join(f'<tr><td port="p{i}" bgcolor="#FFF7D6" style="rounded" cellpadding="10">{t}</td></tr>'
                   for i, t in enumerate(labels))
    return f'<table border="0" cellborder="1" cellspacing="14" color="#9A7B00">{rows}</table>'

DIAGRAMS: dict[str, str] = {}

# ---------------------------------------------------------------------------
DIAGRAMS["01_cluster_architecture"] = f"""
digraph G {{ {HEADER}
  rankdir=LR;
  label=<<b>Spark application on a cluster</b><br/><font point-size="11">1 driver plans the work, N executors do it. The cluster manager only hands out machines.</font>>;

  subgraph cluster_driver {{
    label=<<b>DRIVER</b> (1 per application)>; style="rounded,filled"; {DRIVER} fontcolor="#1F5FAD";
    session [label="SparkSession\\nyour code runs here" {DRIVER}];
    dag     [label="DAG Scheduler\\njob → stages\\n(cut at every shuffle)" {DRIVER}];
    ts      [label="Task Scheduler\\nstage → tasks\\n(1 task per partition)" {DRIVER}];
    session -> dag -> ts;
  }}

  cm [label=<<b>CLUSTER MANAGER</b><br/>Standalone · YARN · Kubernetes<br/><font point-size="10">gives CPU + memory, nothing else</font>> {CM}];

  subgraph cluster_w1 {{
    label="Worker node 1"; style="rounded,dashed"; color="#888888";
    e1 [shape=plain style="" label=<
      <table border="1" cellborder="1" cellspacing="0" cellpadding="6" color="#1E7A3C" bgcolor="#DDF3E4">
        <tr><td colspan="2"><b>EXECUTOR</b> (a JVM process)</td></tr>
        <tr><td bgcolor="#FFF7D6">task slot (core)</td><td bgcolor="#FFF7D6">task slot (core)</td></tr>
        <tr><td colspan="2" bgcolor="#FFFFFF">block manager: cache + shuffle files</td></tr>
      </table>>];
  }}
  subgraph cluster_w2 {{
    label="Worker node 2"; style="rounded,dashed"; color="#888888";
    e2 [shape=plain style="" label=<
      <table border="1" cellborder="1" cellspacing="0" cellpadding="6" color="#1E7A3C" bgcolor="#DDF3E4">
        <tr><td colspan="2"><b>EXECUTOR</b> (a JVM process)</td></tr>
        <tr><td bgcolor="#FFF7D6">task slot (core)</td><td bgcolor="#FFF7D6">task slot (core)</td></tr>
        <tr><td colspan="2" bgcolor="#FFFFFF">block manager: cache + shuffle files</td></tr>
      </table>>];
  }}

  storage [label="DATA\\nS3 / MinIO · HDFS · ADLS · JDBC" shape=cylinder {STORE}];

  ts -> cm [label=" 1. ask for executors" ltail=cluster_driver];
  cm -> e1 [label=" 2. launch"];
  cm -> e2 [label=" 2. launch"];
  ts -> e1 [label=" 3. send tasks (code + partition)" style=dashed color="#1F5FAD" fontcolor="#1F5FAD" constraint=false];
  ts -> e2 [style=dashed color="#1F5FAD" constraint=false];
  e1 -> storage [label=" read / write" dir=both];
  e2 -> storage [dir=both];
  e2 -> session [label=" 4. status + small results" style=dotted constraint=false];
}}
"""

# ---------------------------------------------------------------------------
DIAGRAMS["02_spark_connect_chowdeck"] = f"""
digraph G {{ {HEADER}
  rankdir=LR;
  label=<<b>YOUR setup: Spark Connect (client–server)</b><br/><font point-size="11">The notebook never runs Spark. It sends a plan; the server is the driver.</font>>;

  client [label=<<b>Your laptop</b> (VS Code / python script)<br/>pyspark client (thin, no JVM)<br/><font point-size="10">DataFrame API builds an UNRESOLVED plan</font>> {CLIENT}];

  subgraph cluster_docker {{
    label="Docker network (docker-compose, profile spark)"; style="rounded,dashed"; color="#888888";
    connect [label=<<b>chowdeck-spark-connect</b><br/>Spark Connect server = THE DRIVER<br/>analyse · optimise · schedule<br/><font point-size="10">UI http://127.0.0.1:4040</font>> {DRIVER}];
    master  [label=<<b>chowdeck-spark-master</b><br/>cluster manager (standalone)<br/><font point-size="10">UI :8090</font>> {CM}];
    worker  [shape=plain style="" label=<
      <table border="1" cellborder="1" cellspacing="0" cellpadding="6" color="#1E7A3C" bgcolor="#DDF3E4">
        <tr><td colspan="2"><b>chowdeck-spark-worker</b> (4 cores · 3 GB, UI :8091)</td></tr>
        <tr><td bgcolor="#FFFFFF" colspan="2">executor for the Connect app: <b>2 cores · 1 GB</b></td></tr>
        <tr><td bgcolor="#FFF7D6">slot</td><td bgcolor="#FFF7D6">slot</td></tr>
      </table>>];
    history [label="chowdeck-spark-history\\nreads event logs\\nUI :18080" {STORE}];
    polaris [label="Polaris (REST catalog)\\nwhich files = which table" {CM}];
    minio   [label="MinIO (S3)\\ns3a://landing · s3a://lakehouse" shape=cylinder {STORE}];
  }}

  client  -> connect [label=" plan as protobuf\\n gRPC :15002"];
  connect -> client  [label=" results as Arrow batches" style=dashed];
  connect -> master  [label=" executors?"];
  master  -> worker  [label=" launch"];
  connect -> worker  [label=" tasks" color="#1F5FAD" fontcolor="#1F5FAD"];
  connect -> polaris [label=" table metadata"];
  worker  -> minio   [label=" Parquet files" dir=both];
  connect -> history [label=" event log" style=dotted];
}}
"""

# ---------------------------------------------------------------------------
DIAGRAMS["03_job_stage_task"] = f"""
digraph G {{ {HEADER}
  rankdir=LR;
  label=<<b>One action → one job → stages (cut at shuffles) → tasks (one per partition)</b>>;

  code [shape=note {CLIENT} label=<<font face="Consolas">orders = spark.read.parquet(path)<br align="left"/>  .filter(col("status") == "delivered")<br align="left"/>  .groupBy("city")<br align="left"/>  .agg(sum("amount"))<br align="left"/><br align="left"/>orders.show()   <b># ACTION</b><br align="left"/></font>>];

  subgraph cluster_job {{
    label=<<b>JOB 0</b> (created by .show())>; style="rounded,filled"; fillcolor="#F7FAFF"; color="#1F5FAD";
    subgraph cluster_s0 {{
      label=<<b>STAGE 0</b>: scan → filter → partial sum<br/><font point-size="10">narrow work, pipelined in one pass</font>>; style="rounded,filled"; {EXEC}
      t3 [label="task 3\\nfile split 3" {TASK}];
      t2 [label="task 2\\nfile split 2" {TASK}];
      t1 [label="task 1\\nfile split 1" {TASK}];
      t0 [label="task 0\\nfile split 0" {TASK}];
    }}
    shuffle [label="SHUFFLE\\nrows move so each city\\nlands in one partition" shape=hexagon {HOT}];
    subgraph cluster_s1 {{
      label=<<b>STAGE 1</b>: final sum per city>; style="rounded,filled"; {EXEC}
      r1 [label="task 1\\ncities I–Z" {TASK}];
      r0 [label="task 0\\ncities A–H" {TASK}];
    }}
  }}
  result [label="driver\\nprints 20 rows" {DRIVER}];

  code -> t2 [lhead=cluster_job label=" action submits\\n a job"];
  t0 -> shuffle; t1 -> shuffle; t2 -> shuffle; t3 -> shuffle;
  shuffle -> r0; shuffle -> r1;
  r0 -> result; r1 -> result;
}}
"""

# ---------------------------------------------------------------------------
DIAGRAMS["04_narrow_vs_wide"] = f"""
digraph G {{ {HEADER}
  rankdir=LR; ranksep=1.4;
  label=<<b>Narrow vs wide transformations</b><br/><font point-size="11">Narrow: each output partition needs ONE input partition. Wide: it needs ALL of them → shuffle.</font>>;

  subgraph cluster_n {{
    label=<<b>NARROW</b>  select · filter · withColumn · map · union · coalesce>; style="rounded,filled"; {EXEC}
    nin  [shape=plain style="" label=<{parts("partition 1", "partition 2", "partition 3")}>];
    nout [shape=plain style="" label=<{parts("partition 1'", "partition 2'", "partition 3'")}>];
    nin:p0 -> nout:p0; nin:p1 -> nout:p1; nin:p2 -> nout:p2;
  }}
  subgraph cluster_w {{
    label=<<b>WIDE</b>  groupBy · join · distinct · orderBy · repartition · window>; style="rounded,filled"; {HOT}
    win  [shape=plain style="" label=<{parts("partition 1", "partition 2", "partition 3")}>];
    wout [shape=plain style="" label=<{parts("keys A–I", "keys J–R", "keys S–Z")}>];
    win:p0 -> wout:p0; win:p0 -> wout:p1; win:p0 -> wout:p2;
    win:p1 -> wout:p0; win:p1 -> wout:p1; win:p1 -> wout:p2;
    win:p2 -> wout:p0; win:p2 -> wout:p1; win:p2 -> wout:p2;
  }}
}}
"""


# ---------------------------------------------------------------------------
DIAGRAMS["05_catalyst"] = f"""
digraph G {{ {HEADER}
  rankdir=TB; nodesep=0.5; ranksep=0.35;
  label=<<b>Catalyst: how a DataFrame or SQL query becomes running code</b><br/><font point-size="11">The same pipeline for SQL, Python, Scala and Spark Connect: that is why they perform the same.</font>>;

  q   [label="SQL text\\nor DataFrame code" {CLIENT}];
  u   [label="Unresolved\\nlogical plan\\n(names not checked)" {DRIVER}];
  a   [label="Analyzed\\nlogical plan\\n(columns + types known)" {DRIVER}];
  o   [label="Optimized\\nlogical plan" {DRIVER}];
  p   [label="Physical plans\\n(candidate strategies)" {EXEC}];
  s   [label="Selected\\nphysical plan" {EXEC}];
  c   [label="Whole-stage codegen\\n(Tungsten bytecode)" {TASK}];
  run [label="Tasks on\\nexecutors" {TASK}];

  cat [label="Catalog\\n(tables, columns, functions)" shape=cylinder {STORE}];
  rules [label="Rules: predicate pushdown, column pruning,\\nconstant folding, filter/join reordering" shape=note fillcolor="#FFFFFF"];
  cost  [label="Statistics + cost:\\nbroadcast or sort-merge join?" shape=note fillcolor="#FFFFFF"];
  aqe   [label="AQE (runtime): re-plan with REAL sizes\\ncoalesce partitions · switch join · split skew" shape=note {HOT}];

  q -> u [label=" parse"]; u -> a [label=" analysis"]; a -> o [label=" optimization"];
  o -> p [label=" planning"]; p -> s; s -> c; c -> run;
  cat -> a [style=dashed]; rules -> o [style=dashed]; cost -> s [style=dashed];
  run -> aqe [label=" stage finished:\\n real stats" style=dashed color="#B3261E" fontcolor="#B3261E"];
  aqe -> s [style=dashed color="#B3261E"];

  {{rank=same; a; cat}} {{rank=same; o; rules}} {{rank=same; s; cost}} {{rank=same; run; aqe}}
}}
"""

# ---------------------------------------------------------------------------
DIAGRAMS["06_shuffle"] = f"""
digraph G {{ {HEADER}
  rankdir=LR; ranksep=1.0;
  label=<<b>Inside a shuffle</b><br/><font point-size="11">Map side WRITES files to local disk (one block per reducer); reduce side FETCHES its block from every map task over the network.</font>>;

  subgraph cluster_map {{
    label=<<b>Stage N (map side)</b>>; style="rounded,filled"; {EXEC}
    m1 [shape=plain style="" label=<<table border="1" cellborder="1" cellspacing="0" cellpadding="5" bgcolor="#FFF7D6" color="#9A7B00"><tr><td colspan="3"><b>map task 1</b> → shuffle file</td></tr><tr><td bgcolor="#DCEBFF">blk 0</td><td bgcolor="#FFE9CC">blk 1</td><td bgcolor="#FBE0E0">blk 2</td></tr></table>>];
    m2 [shape=plain style="" label=<<table border="1" cellborder="1" cellspacing="0" cellpadding="5" bgcolor="#FFF7D6" color="#9A7B00"><tr><td colspan="3"><b>map task 2</b> → shuffle file</td></tr><tr><td bgcolor="#DCEBFF">blk 0</td><td bgcolor="#FFE9CC">blk 1</td><td bgcolor="#FBE0E0">blk 2</td></tr></table>>];
    m3 [shape=plain style="" label=<<table border="1" cellborder="1" cellspacing="0" cellpadding="5" bgcolor="#FFF7D6" color="#9A7B00"><tr><td colspan="3"><b>map task 3</b> → shuffle file</td></tr><tr><td bgcolor="#DCEBFF">blk 0</td><td bgcolor="#FFE9CC">blk 1</td><td bgcolor="#FBE0E0">blk 2</td></tr></table>>];
  }}
  subgraph cluster_red {{
    label=<<b>Stage N+1 (reduce side)</b>>; style="rounded,filled"; {EXEC}
    r0 [label="reduce task 0\\nhash(key) % 3 == 0" fillcolor="#DCEBFF" color="#1F5FAD"];
    r1 [label="reduce task 1\\nhash(key) % 3 == 1" fillcolor="#FFE9CC" color="#B85C00"];
    r2 [label="reduce task 2\\nhash(key) % 3 == 2" fillcolor="#FBE0E0" color="#B3261E"];
  }}
  cost [shape=note fillcolor="#FFFFFF" label="Cost of a shuffle:\\n• serialize + write to disk\\n• network transfer (M × R blocks)\\n• deserialize, often sort\\n• a stage boundary: wait for ALL map tasks"];

  m1 -> r0 [color="#1F5FAD"]; m1 -> r1 [color="#B85C00"]; m1 -> r2 [color="#B3261E"];
  m2 -> r0 [color="#1F5FAD"]; m2 -> r1 [color="#B85C00"]; m2 -> r2 [color="#B3261E"];
  m3 -> r0 [color="#1F5FAD"]; m3 -> r1 [color="#B85C00"]; m3 -> r2 [color="#B3261E"];
  r2 -> cost [style=invis];
}}
"""

# ---------------------------------------------------------------------------
DIAGRAMS["07_join_strategies"] = f"""
digraph G {{ {HEADER}
  rankdir=TB; nodesep=0.35;
  label=<<b>The two join strategies you meet every day</b>>;

  subgraph cluster_bhj {{
    label=<<b>BROADCAST HASH JOIN</b> — small side ≤ spark.sql.autoBroadcastJoinThreshold (10 MB)<br/><font point-size="10">no shuffle of the big table</font>>; style="rounded,filled"; fillcolor="#F4FBF6"; color="#1E7A3C";
    small [label="small table\\n(cities, 50 rows)" {STORE}];
    drv   [label="driver collects it,\\nbuilds a hash table" {DRIVER}];
    b1 [label="big partition 1\\n+ copy of hash table" {TASK}];
    b2 [label="big partition 2\\n+ copy of hash table" {TASK}];
    b3 [label="big partition 3\\n+ copy of hash table" {TASK}];
    small -> drv; drv -> b1 [label=" broadcast"]; drv -> b2; drv -> b3;
  }}

  subgraph cluster_smj {{
    label=<<b>SORT-MERGE JOIN</b> — both sides big (the default)<br/><font point-size="10">both sides shuffled by the join key, sorted, then merged</font>>; style="rounded,filled"; fillcolor="#FFF6F6"; color="#B3261E";
    L [label="orders\\n(big)" {STORE}];
    R [label="order_items\\n(big)" {STORE}];
    sh [label="SHUFFLE both sides\\nby hash(order_id)" shape=hexagon {HOT}];
    k1 [label="keys 0..k\\nsort L · sort R · merge" {TASK}];
    k2 [label="keys k..n\\nsort L · sort R · merge" {TASK}];
    L -> sh; R -> sh; sh -> k1; sh -> k2;
  }}
}}
"""

# ---------------------------------------------------------------------------
DIAGRAMS["08_executor_memory"] = f"""
digraph G {{ {HEADER}
  label=<<b>Executor memory (unified memory manager)</b><br/><font point-size="11">Numbers for YOUR executor: spark.executor.memory = 1g</font>>;
  mem [shape=plain style="" label=<
  <table border="0" cellborder="1" cellspacing="0" cellpadding="8">
    <tr><td colspan="2" bgcolor="#EEEEEE"><b>Container / pod memory the cluster manager reserves</b> = heap + overhead</td></tr>
    <tr><td rowspan="5" bgcolor="#DCEBFF" width="120"><b>JVM heap</b><br/>spark.executor.memory<br/><b>1024 MB</b></td>
        <td bgcolor="#EEEEEE" align="left"><b>Reserved</b> 300 MB (fixed) — Spark internals</td></tr>
    <tr><td bgcolor="#DDF3E4" align="left"><b>Unified memory</b> = (1024 − 300) × spark.memory.fraction 0.6 ≈ <b>434 MB</b></td></tr>
    <tr><td bgcolor="#FFFFFF" align="left">   ├ <b>Storage</b> ≈ 217 MB (spark.memory.storageFraction 0.5): cache(), broadcast</td></tr>
    <tr><td bgcolor="#FFFFFF" align="left">   └ <b>Execution</b> ≈ 217 MB: shuffle, sort, join, aggregation buffers<br/>     the two BORROW from each other; execution can evict cached blocks</td></tr>
    <tr><td bgcolor="#FFF7D6" align="left"><b>User memory</b> ≈ 290 MB (the other 0.4): your objects, UDF data structures</td></tr>
    <tr><td bgcolor="#FBE0E0"><b>Overhead</b><br/>off-heap</td><td bgcolor="#FBE0E0" align="left">spark.executor.memoryOverhead = max(384 MB, 10 %): JVM metadata, threads, netty buffers,<br/><b>Python workers for UDFs live OUTSIDE the heap</b> (+ spark.executor.pyspark.memory)</td></tr>
    <tr><td colspan="2" bgcolor="#FFFFFF" align="left"><b>When execution memory runs out</b> → Spark SPILLS to disk (slow, but survives).<br/><b>When the container limit is exceeded</b> → the cluster manager KILLS the executor (exit 137 / "container killed").</td></tr>
  </table>>];
}}
"""

# ---------------------------------------------------------------------------
DIAGRAMS["09_skew_salting"] = f"""
digraph G {{ {HEADER}
  rankdir=TB; nodesep=0.2;
  label=<<b>Data skew and salting</b><br/><font point-size="11">A stage finishes when its SLOWEST task finishes. Bar = task duration.</font>>;
  before [shape=plain style="" label=<
   <table border="0" cellborder="0" cellspacing="4" cellpadding="3">
    <tr><td colspan="3" align="left"><b>BEFORE</b>: groupBy("restaurant_id") — restaurant 1 has 60 % of all orders</td></tr>
    {bar("task 0 (restaurant 1)", 420, "#B3261E", "6,000,000 rows · 9 min")}
    {bar("task 1", 16, "#1E7A3C", "20 s")}
    {bar("task 2", 16, "#1E7A3C", "20 s")}
    {bar("task 3", 16, "#1E7A3C", "20 s")}
   </table>>];
  after [shape=plain style="" label=<
   <table border="0" cellborder="0" cellspacing="4" cellpadding="3">
    <tr><td colspan="3" align="left"><b>AFTER</b>: salt = floor(rand() * 8) → groupBy(restaurant_id, salt) → groupBy(restaurant_id)</td></tr>
    {bar("8 tasks (restaurant 1, salt 0–7)", 56, "#9A7B00", "750k rows each · 70 s")}
    {bar("other tasks", 16, "#1E7A3C", "20 s")}
    {bar("2nd, tiny aggregation", 4, "#1F5FAD", "2 s")}
   </table>>];
  fix [shape=note fillcolor="#FFFFFF" label="Fixes, in the order to try them:\\l1. AQE skew join (spark.sql.adaptive.skewJoin.enabled): joins only, free\\l2. broadcast the small side: no shuffle, so no skew\\l3. handle the hot key separately (very often it is NULL!)\\l4. salting (aggregations and joins): manual, always works\\l"];
  before -> after [label=" salt the hot key"];
  after -> fix [style=invis];
}}
"""


# ---------------------------------------------------------------------------
DIAGRAMS["10_parquet_layout"] = f"""
digraph G {{ {HEADER}
  rankdir=LR;
  label=<<b>A Parquet file</b><br/><font point-size="11">Columnar + min/max statistics = Spark reads only the columns and row groups it needs.</font>>;
  f [shape=plain style="" label=<
   <table border="0" cellborder="1" cellspacing="0" cellpadding="7">
    <tr><td colspan="3" bgcolor="#EEEEEE"><b>orders/part-00000.zstd.parquet</b> (aim for 128 MB – 1 GB)</td></tr>
    <tr><td rowspan="1" bgcolor="#DCEBFF"><b>Row group 1</b><br/>~128 MB of rows</td>
        <td bgcolor="#FFF7D6">column chunk <b>order_id</b><br/>pages…</td>
        <td bgcolor="#FFF7D6">column chunk <b>city</b> · <b>amount</b> · …<br/>pages… (dictionary + RLE encoded, zstd)</td></tr>
    <tr><td bgcolor="#DCEBFF"><b>Row group 2</b></td><td bgcolor="#FFF7D6">order_id</td><td bgcolor="#FFF7D6">city · amount · …</td></tr>
    <tr><td colspan="3" bgcolor="#DDF3E4" align="left"><b>Footer</b>: schema · offsets of every column chunk ·<br/>per row group and column: <b>min, max, null count</b></td></tr>
   </table>>];
  pr [shape=note fillcolor="#FFFFFF" label="COLUMN PRUNING\\nselect('city','amount')\\n→ only those column chunks are read"];
  pp [shape=note fillcolor="#FFFFFF" label="PREDICATE PUSHDOWN\\nfilter(amount > 50000)\\n→ row groups whose max ≤ 50000 are skipped\\n(works best when data is sorted / clustered)"];
  f -> pr [style=dashed]; f -> pp [style=dashed];
}}
"""

# ---------------------------------------------------------------------------
DIAGRAMS["11_deploy_modes"] = f"""
digraph G {{ {HEADER}
  rankdir=TB;
  label=<<b>Deploy modes: where does the driver run?</b>>;
  subgraph cluster_client {{
    label=<<b>CLIENT mode</b> (notebooks, spark-shell, debugging)<br/><font point-size="10">driver dies if your laptop sleeps</font>>; style="rounded,filled"; fillcolor="#FAFAFA"; color="#888888";
    c_drv [label="your machine\\nDRIVER" {DRIVER}];
    c_e1 [label="executor" {EXEC}]; c_e2 [label="executor" {EXEC}];
    c_drv -> c_e1; c_drv -> c_e2;
  }}
  subgraph cluster_cluster {{
    label=<<b>CLUSTER mode</b> (production: spark-submit --deploy-mode cluster)<br/><font point-size="10">driver runs on a cluster node; you can disconnect</font>>; style="rounded,filled"; fillcolor="#FAFAFA"; color="#888888";
    k_sub [label="spark-submit\\n(Airflow, CI)" {CLIENT}];
    k_drv [label="cluster node\\nDRIVER" {DRIVER}];
    k_e1 [label="executor" {EXEC}]; k_e2 [label="executor" {EXEC}];
    k_sub -> k_drv [label=" submit + leave"]; k_drv -> k_e1; k_drv -> k_e2;
  }}
  subgraph cluster_connect {{
    label=<<b>SPARK CONNECT</b> (your setup, Spark 3.4+)<br/><font point-size="10">a long-running driver server; many thin clients</font>>; style="rounded,filled"; fillcolor="#FAFAFA"; color="#888888";
    s_cli [label="thin clients\\n(notebook, script, app)" {CLIENT}];
    s_drv [label="Connect server\\nDRIVER" {DRIVER}];
    s_e1 [label="executor" {EXEC}]; s_e2 [label="executor" {EXEC}];
    s_cli -> s_drv [label=" gRPC"]; s_drv -> s_e1; s_drv -> s_e2;
  }}
}}
"""

# ---------------------------------------------------------------------------
DIAGRAMS["12_partition_lifecycle"] = f"""
digraph G {{ {HEADER}
  rankdir=LR;
  label=<<b>How many partitions? It changes three times</b>>;
  files [label="Input files\\n(e.g. 3 × 300 MB Parquet)" shape=folder {STORE}];
  inp   [label="READ partitions\\n≈ total size / spark.sql.files.maxPartitionBytes (128 MB)\\n→ ~8 partitions\\n(many tiny files: openCostInBytes packs them)" {EXEC}];
  shp   [label="SHUFFLE partitions\\nspark.sql.shuffle.partitions = 200\\nAQE coalesces small ones\\n(advisoryPartitionSizeInBytes 64 MB)" {HOT}];
  outp  [label="WRITE\\n1 file per task per partition value\\nrepartition / coalesce first\\nto control the file count" {TASK}];
  out   [label="Output files" shape=folder {STORE}];
  files -> inp -> shp -> outp -> out;
  inp -> shp [label=" groupBy / join"];
}}
"""

# ---------------------------------------------------------------------------
DIAGRAMS["13_production_job"] = f"""
digraph G {{ {HEADER}
  rankdir=LR; nodesep=0.5; newrank=true;
  label=<<b>Anatomy of a production Spark job</b><br/><font point-size="11">Same shape as your bronze.py: small pure functions, one main(), safe to re-run.</font>>;
  orch [label="Scheduler\\nAirflow · cron · CI\\nretries, alerts" {CLIENT}];
  subgraph cluster_job {{
    label=<<b>job.py</b>  main(argv) → exit code>; style="rounded,filled"; fillcolor="#F7FAFF"; color="#1F5FAD";
    args [label="1. parse args\\n--date --env\\n(no hard-coded paths)" {DRIVER}];
    sess [label="2. SparkSession\\nconfig from env" {DRIVER}];
    ext  [label="3. EXTRACT\\nexplicit schema\\nread only the slice" {EXEC}];
    tr   [label="4. TRANSFORM\\npure functions\\nDataFrame in → out\\n(unit tested)" {EXEC}];
    dq   [label="5. VALIDATE\\nrow counts, nulls,\\nkeys (DQ gate)" {HOT}];
    load [label="6. LOAD idempotently\\noverwrite partition\\nor MERGE on key" {EXEC}];
    obs  [label="7. LOG + METRICS\\nrows in/out, duration" {TASK}];
    args -> sess -> ext -> tr;
    tr -> dq;
    obs -> load -> dq [dir=back];
    {{rank=same; tr; dq}} {{rank=same; ext; load}} {{rank=same; sess; obs}}
  }}
  orch -> args [label=" spark-submit\\n python -m"];
  obs -> orch [label=" exit 0 = success\\n exit 1 = retry/alert" style=dashed constraint=false];
}}
"""

# ---------------------------------------------------------------------------
DIAGRAMS["14_rdd_dataframe"] = f"""
digraph G {{ {HEADER}
  rankdir=TB;
  label=<<b>The three APIs, one engine</b>>;
  api [shape=plain style="" label=<
   <table border="0" cellborder="1" cellspacing="0" cellpadding="8">
    <tr><td bgcolor="#EEEEEE"></td><td bgcolor="#EEEEEE"><b>RDD</b> (2011)</td><td bgcolor="#EEEEEE"><b>DataFrame</b> (2015)</td><td bgcolor="#EEEEEE"><b>Dataset</b> (Scala/Java)</td></tr>
    <tr><td align="left"><b>What</b></td><td>distributed collection<br/>of JVM/Python objects</td><td>distributed table:<br/>rows + named, typed columns</td><td>DataFrame with a<br/>compile-time type</td></tr>
    <tr><td align="left"><b>Schema</b></td><td bgcolor="#FBE0E0">none (opaque objects)</td><td bgcolor="#DDF3E4">yes</td><td bgcolor="#DDF3E4">yes</td></tr>
    <tr><td align="left"><b>Optimized by Catalyst</b></td><td bgcolor="#FBE0E0">no — runs your lambdas as written</td><td bgcolor="#DDF3E4">yes</td><td bgcolor="#DDF3E4">yes (lambdas less so)</td></tr>
    <tr><td align="left"><b>Memory format</b></td><td bgcolor="#FBE0E0">Java/Python objects</td><td bgcolor="#DDF3E4">Tungsten binary rows</td><td bgcolor="#DDF3E4">Tungsten + encoders</td></tr>
    <tr><td align="left"><b>In Python</b></td><td>yes (classic only)</td><td bgcolor="#DDF3E4"><b>use this</b></td><td>not available</td></tr>
    <tr><td align="left"><b>Spark Connect</b></td><td bgcolor="#FBE0E0">not supported</td><td bgcolor="#DDF3E4">supported</td><td>Scala client only</td></tr>
   </table>>];
  below [label="All of them still execute as RDD operations on executors (the RDD is the engine's assembly language)" shape=box {STORE}];
  api -> below;
}}
"""

# ---------------------------------------------------------------------------
DIAGRAMS["15_aqe"] = f"""
digraph G {{ {HEADER}
  rankdir=LR;
  label=<<b>Adaptive Query Execution (on by default since Spark 3.2)</b><br/><font point-size="11">Plans with guesses, then re-plans after each shuffle stage using REAL sizes.</font>>;
  s1 [label="run stage 1\\n(map side of shuffle)" {EXEC}];
  st [label="real statistics:\\nbytes per shuffle partition" {TASK}];
  re [label="re-optimize\\nthe rest of the plan" {DRIVER}];
  a1 [label="COALESCE\\n200 tiny partitions → 6" {EXEC}];
  a2 [label="SWITCH JOIN\\nsort-merge → broadcast\\n(one side turned out small)" {EXEC}];
  a3 [label="SPLIT SKEW\\none 2 GB partition → 8 pieces" {HOT}];
  s2 [label="run next stage" {EXEC}];
  s1 -> st -> re; re -> a1; re -> a2; re -> a3; a1 -> s2; a2 -> s2; a3 -> s2;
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
