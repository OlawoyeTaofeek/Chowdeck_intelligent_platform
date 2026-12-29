"""RDD lab: the low-level API, run with CLASSIC Spark (spark-submit), because Spark Connect has no RDDs.

Run it from notebook 003 (Part 3), or by hand:
    docker exec chowdeck-jupyter env -u SPARK_REMOTE spark-submit \
        --master spark://spark-master:7077 --conf spark.driver.host=jupyter \
        /home/spark/notebooks/spark_course/rdd_lab.py
"""

from pyspark.sql import SparkSession


def title(text: str) -> None:
    print(f"\n=== {text} ===")


def main() -> None:
    spark = SparkSession.builder.appName("rdd-lab").getOrCreate()
    sc = spark.sparkContext  # exists in classic Spark only
    sc.setLogLevel("ERROR")

    title("1. An RDD is a distributed collection split into partitions")
    nums = sc.parallelize(range(1, 11), numSlices=3)
    print("partitions:", nums.getNumPartitions())
    print("glom() shows each partition's contents:", nums.glom().collect())

    title("2. Transformations are lazy; actions run a job")
    squares = nums.map(lambda x: x * x)              # nothing runs yet
    evens = squares.filter(lambda x: x % 2 == 0)     # still nothing
    print("collect() (an action):", evens.collect())
    print("reduce():", squares.reduce(lambda a, b: a + b))

    title("3. Lineage: how Spark can rebuild a lost partition")
    print(evens.toDebugString().decode())

    title("4. Key-value RDDs: reduceByKey vs groupByKey")
    sales = sc.parallelize([("Lagos", 5), ("Accra", 3), ("Lagos", 7), ("Abuja", 2), ("Accra", 4)], 2)
    # reduceByKey combines values INSIDE each partition first (map-side combine), then shuffles small results
    print("reduceByKey:", sorted(sales.reduceByKey(lambda a, b: a + b).collect()))
    # groupByKey shuffles EVERY value, then you sum: same answer, far more data moved, OOM risk on hot keys
    print("groupByKey :", sorted(sales.groupByKey().mapValues(sum).collect()))

    title("5. mapPartitions: run setup once per partition, not once per row")

    def tag_partition(rows):
        connection = "pretend-db-connection"           # e.g. open ONE connection per partition
        for row in rows:
            yield (connection, row)

    print(nums.mapPartitions(tag_partition).take(3))

    title("6. Shared variables (classic only): broadcast + accumulator")
    city_names = sc.broadcast({1: "Lagos", 2: "Abuja", 3: "Accra"})   # read-only copy per executor
    bad_rows = sc.accumulator(0)                                       # executors add, driver reads

    def to_name(city_id):
        if city_id not in city_names.value:
            bad_rows.add(1)
            return None
        return city_names.value[city_id]

    print(sc.parallelize([1, 2, 3, 9, 2, 7]).map(to_name).collect())
    print("bad rows counted by the accumulator:", bad_rows.value)

    title("7. Persist: keep a partition set for reuse")
    nums.cache()
    print("count:", nums.count(), "| is cached:", nums.is_cached, "| storage level:", nums.getStorageLevel())

    title("8. DataFrame <-> RDD")
    df = spark.createDataFrame([(1, "Lagos"), (2, "Accra")], "city_id INT, name STRING")
    print("df.rdd.getNumPartitions():", df.rdd.getNumPartitions())
    print("rows as RDD:", df.rdd.map(lambda r: r.name.upper()).collect())

    spark.stop()


if __name__ == "__main__":
    main()
