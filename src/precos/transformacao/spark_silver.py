"""Versao PySpark da camada silver, para volume de producao.

A versao pandas em ``silver.py`` resolve o desenvolvimento e os testes. Quando
a base passa de alguns milhoes de itens - que e o caso ao varrer varios anos do
PNCP e do portal federal - a mesma logica roda aqui, distribuida.

Execucao:
    spark-submit --master local[*] src/precos/transformacao/spark_silver.py \
        --bronze data/bronze --silver data/silver
"""

from __future__ import annotations

import argparse
from decimal import Decimal

try:  # pyspark e dependencia opcional (extra "spark")
    from pyspark.sql import DataFrame, SparkSession
    from pyspark.sql import functions as F
    from pyspark.sql.types import FloatType, StringType, StructField, StructType
except ImportError:  # pragma: no cover
    SparkSession = None  # type: ignore[assignment]

from precos.transformacao.normalizacao import normalizar_item

ESQUEMA_NORMALIZACAO = StructType(
    [
        StructField("descricao_limpa", StringType(), True),
        StructField("descricao_normalizada", StringType(), True),
        StructField("unidade_canonica", StringType(), True),
        StructField("fator_embalagem", FloatType(), True),
        StructField("preco_unitario_canonico", FloatType(), True),
    ]
) if SparkSession is not None else None


def _udf_normalizar():
    """UDF que reaproveita exatamente a mesma funcao da versao pandas.

    Reutilizar a funcao (em vez de reimplementar em Spark SQL) garante que
    silver pandas e silver Spark produzam o mesmo resultado - o que e testado
    em ``tests/test_paridade_spark.py``.
    """

    def _aplicar(descricao: str, unidade: str | None, preco: float):
        if descricao is None or preco is None or preco <= 0:
            return None
        r = normalizar_item(descricao, unidade, Decimal(str(preco)))
        return (
            r.descricao_limpa,
            r.descricao_normalizada,
            r.unidade,
            float(r.fator_embalagem),
            float(r.preco_canonico),
        )

    return F.udf(_aplicar, ESQUEMA_NORMALIZACAO)


def construir_silver_spark(bronze: "DataFrame") -> "DataFrame":
    normalizar = _udf_normalizar()

    base = (
        bronze.filter(
            F.col("descricao").isNotNull()
            & F.col("preco_unitario").isNotNull()
            & F.col("data_resultado").isNotNull()
            & (F.col("preco_unitario") > 0)
            & (F.length(F.col("descricao")) >= 8)
        )
        .dropDuplicates(["id_externo"])
        .withColumn(
            "norm",
            normalizar(F.col("descricao"), F.col("unidade_medida"), F.col("preco_unitario")),
        )
    )

    return (
        base.select(
            "id_externo",
            "fonte",
            "id_contratacao",
            F.col("descricao").alias("descricao_original"),
            F.col("norm.descricao_limpa").alias("descricao_limpa"),
            F.col("norm.descricao_normalizada").alias("descricao_normalizada"),
            F.col("norm.descricao_normalizada").alias("tokens"),
            "codigo_catalogo",
            "grupo_catalogo",
            F.col("norm.unidade_canonica").alias("unidade_canonica"),
            F.col("norm.fator_embalagem").alias("fator_embalagem"),
            "quantidade",
            "preco_unitario",
            F.col("norm.preco_unitario_canonico").alias("preco_unitario_canonico"),
            F.to_date("data_resultado").alias("data_resultado"),
            F.date_format(F.to_date("data_resultado"), "yyyy-MM").alias("ano_mes"),
            "uf",
            "modalidade",
            "orgao_cnpj",
            "fornecedor_cnpj",
        )
        .filter(F.size(F.split(F.col("descricao_normalizada"), " ")) >= 2)
        .dropDuplicates(["orgao_cnpj", "descricao_normalizada", "data_resultado", "preco_unitario"])
    )


def main() -> None:  # pragma: no cover
    parser = argparse.ArgumentParser(description="Camada silver em PySpark")
    parser.add_argument("--bronze", required=True)
    parser.add_argument("--silver", required=True)
    parser.add_argument("--particoes", type=int, default=8)
    args = parser.parse_args()

    if SparkSession is None:
        raise SystemExit('pyspark nao instalado: pip install -e ".[spark]"')

    spark = (
        SparkSession.builder.appName("precos-silver")
        .config("spark.sql.shuffle.partitions", args.particoes)
        .getOrCreate()
    )
    bronze = spark.read.parquet(args.bronze)
    silver = construir_silver_spark(bronze)
    silver.write.mode("overwrite").partitionBy("ano_mes").parquet(args.silver)
    print(f"silver gravado: {silver.count()} registros")
    spark.stop()


if __name__ == "__main__":  # pragma: no cover
    main()
