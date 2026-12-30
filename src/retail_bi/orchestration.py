"""Orchestration Prefect : flow ETL complet avec planification quotidienne.

Architecture générale
---------------------
Prefect organise le pipeline en TÂCHES (fonctions décorées @task) regroupées
dans un FLOW (fonction décorée @flow).  Chaque tâche est une étape isolée :
si elle échoue, Prefect peut la relancer automatiquement (retries) sans
recommencer tout le pipeline depuis le début.

Ordre d'exécution imposé par les dépendances de données :
    extract  →  transform  →  validate (inclus dans transform)  →  load

Protection du warehouse
-----------------------
On utilise un fichier verrou (.lock) pour empêcher deux runs simultanés
d'écrire dans le warehouse en même temps.  Si un run plante en cours de
chargement, le verrou est libéré dans le bloc finally et le warehouse
précédent (snapshot de secours) est restauré automatiquement.

Planification
-------------
La fonction `deploy()` en bas du fichier crée un déploiement Prefect avec
un CronSchedule : "0 6 * * *" = tous les jours à 06:00.
La timezone est "Africa/Casablanca" comme demandé dans le cahier des charges.

Comment lancer manuellement
----------------------------
    python -m retail_bi.orchestration          # un seul run immédiat
    python -m retail_bi.orchestration deploy   # crée le déploiement planifié
"""

from __future__ import annotations

import logging
import shutil
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from prefect import flow, task
from prefect.schedules import Cron

from retail_bi.config import config

log = logging.getLogger(__name__)


# =============================================================================
# UTILITAIRE : verrou fichier (empêche les écritures concurrentes)
# =============================================================================

class WarehouseLock:
    """Gestionnaire de contexte qui pose un fichier .lock avant d'écrire
    dans le warehouse et le supprime à la sortie (même en cas d'erreur).

    Pourquoi un fichier .lock ?
    ---------------------------
    DuckDB n'autorise qu'une seule connexion en écriture à la fois.
    Si deux runs Prefect se chevauchent (ex. run manuel + run planifié),
    le second échouerait avec une erreur cryptique.  Le verrou fichier
    détecte ce cas AVANT d'ouvrir DuckDB et lève une erreur claire.

    Utilisation :
        with WarehouseLock():
            load_warehouse()   # écriture protégée
    """

    _lock_path: Path = config.paths.warehouse / ".etl.lock"

    def __enter__(self) -> "WarehouseLock":
        if self._lock_path.exists():
            raise RuntimeError(
                f"Warehouse verrouillé par un autre run : {self._lock_path}. "
                "Attendez la fin ou supprimez le verrou manuellement."
            )
        self._lock_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock_path.write_text(
            datetime.now(timezone.utc).isoformat(), encoding="utf-8"
        )
        log.info("Verrou warehouse posé : %s", self._lock_path)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self._lock_path.unlink(missing_ok=True)
        log.info("Verrou warehouse libéré.")
        return False   # on ne supprime pas l'exception


# =============================================================================
# TÂCHE 1 : EXTRACT
# =============================================================================

@task(
    name="extract",
    description="Lit les 4 sources et écrit les snapshots Parquet horodatés.",
    retries=2,           # on réessaie 2 fois en cas d'erreur réseau/fichier
    retry_delay_seconds=10,
    tags=["etl", "extract"],
)
def task_extract() -> Path:
    """Appelle retail_bi.extract.run_extraction et retourne le dossier créé.

    Pourquoi retries=2 ?
    --------------------
    L'extraction HTTP (stores via l'API locale) peut échouer si le serveur
    n'est pas encore prêt.  On réessaie 2 fois avec 10 secondes d'attente.
    Les erreurs 4xx (mauvaise URL) ne sont PAS retriées (logique dans ApiExtractor).

    Valeur de retour
    ----------------
    Le chemin du dossier raw créé, ex. data/raw/20260101T060000_abc12345/
    Ce chemin est passé à la tâche suivante (transform) pour qu'elle sache
    quel snapshot utiliser.
    """
    from retail_bi.extract import (
        ApiExtractor, CsvExtractor, ExcelExtractor,
        SqliteExtractor, run_extraction,
    )

    source = config.paths.source
    raw_dir = config.paths.raw

    run_id_before = {
        d.name for d in raw_dir.iterdir()
        if d.is_dir() and not d.name.startswith(".")
    } if raw_dir.exists() else set()

    results = run_extraction(
        extractors=[
            CsvExtractor(source / "dirty" / "sales.csv"),
            ExcelExtractor(source / "products.xlsx"),
            SqliteExtractor(source / "customers.sqlite"),
            ApiExtractor(config.api.url),
        ],
        raw_dir=raw_dir,
    )

    # Retrouve le nouveau dossier créé par run_extraction
    run_id_after = {
        d.name for d in raw_dir.iterdir()
        if d.is_dir() and not d.name.startswith(".")
    }
    new_folders = run_id_after - run_id_before
    if not new_folders:
        raise RuntimeError("run_extraction n'a créé aucun nouveau dossier.")

    new_folder = raw_dir / sorted(new_folders)[-1]
    total_rows = sum(r.row_count for r in results)
    log.info("Extract OK — %d lignes dans %s", total_rows, new_folder.name)
    return new_folder


# =============================================================================
# TÂCHE 2 : TRANSFORM + VALIDATE (quality gate intégré)
# =============================================================================

@task(
    name="transform",
    description="Nettoie, valide et enrichit les données brutes.",
    retries=0,   # les erreurs de transform sont déterministes : pas de retry
    tags=["etl", "transform"],
)
def task_transform(raw_folder: Path) -> dict:
    """Exécute toute la chaîne de transformation sur le snapshot raw_folder.

    Pourquoi retries=0 ?
    --------------------
    Si la transformation échoue (ex. taux de rejet trop élevé), relancer
    exactement les mêmes données donnera exactement le même résultat.
    Un retry ne servirait à rien et masquerait le vrai problème.

    Ce que fait cette tâche
    -----------------------
    1. Charge les 4 Parquet depuis raw_folder
    2. Supprime les doublons exacts
    3. Normalise (colonnes, types, dates, identifiants)
    4. Rejette les lignes invalides (quantité, remise, date, FK inconnues…)
    5. Sépare les commandes annulées
    6. Enrichit (jointures produits/clients/magasins)
    7. Calcule net_revenue, cost, gross_profit (vectorisé NumPy)
    8. Exécute le quality gate (validate.run_validation)
    9. Sauvegarde dans data/processed/

    Valeur de retour
    ----------------
    Le rapport qualité (dict) qui contient warehouse_publication_allowed.
    La tâche load vérifiera ce flag avant d'écrire dans DuckDB.
    """
    from retail_bi.transform import (
        calculate_financial_metrics,
        enrich_sales,
        load_raw_data,
        normalize_data,
        reject_conflicting_ids,
        reject_inconsistent_orders,
        reject_invalid_rows,
        reject_unknown_foreign_keys,
        remove_exact_duplicates,
        separate_cancelled_orders,
    )
    from retail_bi.validate import ValidationError, run_validation
    import numpy as np
    import pandas as pd

    tables = load_raw_data(raw_folder)
    raw_count = len(tables["sales"])
    tables["sales"]["_source_row_id"] = np.arange(raw_count)

    sales, duplicates = remove_exact_duplicates(tables["sales"])
    sales      = normalize_data(sales)
    products   = normalize_data(tables["products"])
    customers  = normalize_data(tables["customers"])
    stores     = normalize_data(tables["stores"])

    sales, conflicts          = reject_conflicting_ids(sales)
    sales, invalid            = reject_invalid_rows(sales)
    sales, orphans            = reject_unknown_foreign_keys(sales, products, customers, stores)
    sales, inconsistent       = reject_inconsistent_orders(sales)

    rejected = pd.concat([conflicts, invalid, orphans, inconsistent], ignore_index=True)
    accepted, cancelled = separate_cancelled_orders(sales)

    enriched = enrich_sales(accepted, products, customers, stores)
    enriched = calculate_financial_metrics(enriched)

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    report = run_validation(
        raw_sales=tables["sales"],
        sales=enriched,
        products=products,
        customers=customers,
        stores=stores,
        cancelled=cancelled,
        duplicates=duplicates,
        rejected=rejected,
        run_id=run_id,
        output_folder=config.paths.processed.parent / "quality",
    )

    if not report.get("warehouse_publication_allowed"):
        raise ValidationError(
            f"Quality gate FAILED — publication bloquée. "
            f"Erreurs : {report.get('errors')}"
        )

    processed = config.paths.processed
    processed.mkdir(parents=True, exist_ok=True)
    enriched.to_parquet(processed / "sales.parquet",     index=False)
    products.to_parquet(processed / "products.parquet",  index=False)
    customers.to_parquet(processed / "customers.parquet", index=False)
    stores.to_parquet(processed / "stores.parquet",      index=False)

    log.info(
        "Transform OK — %d acceptées, %d rejetées, %d annulées",
        len(enriched), len(rejected), len(cancelled),
    )
    return report


# =============================================================================
# TÂCHE 3 : LOAD (avec protection warehouse)
# =============================================================================

@task(
    name="load",
    description="Charge le star schema DuckDB depuis les Parquet processed.",
    retries=1,
    retry_delay_seconds=5,
    tags=["etl", "load"],
)
def task_load(quality_report: dict) -> None:
    """Charge le warehouse DuckDB en protégeant le snapshot précédent.

    Mécanisme de protection (snapshot de secours)
    ----------------------------------------------
    Avant d'écrire, on copie le warehouse existant dans atlas_retail.backup.duckdb.
    Si le chargement échoue à mi-chemin, on restaure le backup automatiquement.
    Ainsi, le dashboard reste fonctionnel même après un run raté.

    Séquence :
        1. Vérifier que le quality gate a autorisé la publication
        2. Poser le verrou fichier (WarehouseLock)
        3. Copier warehouse → backup
        4. Appeler load.load_warehouse() (DROP + CREATE + INSERT)
        5. Supprimer le backup (run réussi)
        6. En cas d'erreur : restaurer le backup, libérer le verrou

    Pourquoi retries=1 ?
    --------------------
    Un échec de load peut être dû à un verrou DuckDB temporaire (ex. le
    dashboard lit encore le fichier).  Un seul retry après 5 secondes
    suffit généralement.
    """
    from retail_bi.load import load_warehouse

    if not quality_report.get("warehouse_publication_allowed"):
        raise RuntimeError("Publication refusée par le quality gate.")

    db_path     = config.paths.warehouse_db
    backup_path = db_path.with_suffix(".backup.duckdb")

    with WarehouseLock():
        # Sauvegarde du warehouse existant
        if db_path.exists():
            shutil.copy2(db_path, backup_path)
            log.info("Backup warehouse créé : %s", backup_path.name)

        try:
            load_warehouse()
            backup_path.unlink(missing_ok=True)
            log.info("Load OK — backup supprimé.")
        except Exception as exc:
            log.error("Load FAILED : %s — restauration du backup.", exc)
            if backup_path.exists():
                shutil.copy2(backup_path, db_path)
                backup_path.unlink(missing_ok=True)
                log.info("Warehouse précédent restauré.")
            raise


# =============================================================================
# FLOW PRINCIPAL
# =============================================================================

@flow(
    name="atlas_retail_etl",
    description="Pipeline ETL complet Atlas Retail : extract → transform → load.",
    log_prints=True,
)
def etl_flow() -> dict:
    """Flow Prefect qui orchestre les 3 tâches dans l'ordre.

    Qu'est-ce qu'un Flow Prefect ?
    --------------------------------
    Un flow est une fonction Python ordinaire décorée avec @flow.
    Prefect l'exécute, enregistre chaque appel de tâche (@task) dans son
    moteur d'état, et peut rejouer les tâches échouées sans recommencer
    depuis le début.

    Dépendances entre tâches
    ------------------------
    Les tâches sont chaînées par leurs valeurs de retour :
        raw_folder = task_extract()          → Path
        report     = task_transform(raw_folder) → dict
        task_load(report)                    → None

    Prefect comprend automatiquement que transform dépend d'extract
    (il attend que extract soit terminé avant de lancer transform).

    Logging du run
    --------------
    Prefect enregistre automatiquement :
    - run_id unique (UUID généré par Prefect)
    - timestamp de début et de fin de chaque tâche
    - durée de chaque tâche
    - statut (Completed / Failed / Retrying)
    - les exceptions complètes en cas d'échec
    Tout est visible dans l'UI Prefect (http://127.0.0.1:4200).
    """
    t0 = time.perf_counter()
    run_id = str(uuid.uuid4())[:8]
    log.info("=== ETL FLOW START | run_id=%s ===", run_id)

    raw_folder    = task_extract()
    quality_report = task_transform(raw_folder)
    task_load(quality_report)

    elapsed = round(time.perf_counter() - t0, 1)
    log.info("=== ETL FLOW COMPLETE | run_id=%s | %.1fs ===", run_id, elapsed)
    return quality_report


# =============================================================================
# DÉPLOIEMENT PLANIFIÉ (06:00 Africa/Casablanca chaque jour)
# =============================================================================

def deploy() -> None:
    """Lance le flow en mode serve avec planification quotidienne (Prefect 3).

    Syntaxe cron : "0 6 * * *"
    ---------------------------
    - 0  = minute 0
    - 6  = heure 6 (06:00)
    - *  = tous les jours du mois
    - *  = tous les mois
    - *  = tous les jours de la semaine
    → Exécution chaque jour à 06:00 heure de Casablanca.

    Comment démarrer
    ----------------
    Terminal 1 (serveur Prefect UI) :
        prefect server start

    Terminal 2 (lance le scheduler — bloquant) :
        python -m retail_bi.orchestration deploy

    Vérification dans le navigateur :
        http://127.0.0.1:4200
    """
    print("Démarrage du scheduler — 06:00 Africa/Casablanca (Ctrl+C pour arrêter)")
    etl_flow.serve(
        name="atlas-retail-daily",
        schedules=[
            Cron(
                cron="0 6 * * *",
                timezone="Africa/Casablanca",
            )
        ],
    )
    print("Scheduler arrêté.")


# =============================================================================
# POINT D'ENTRÉE
# =============================================================================

if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-8s %(name)s — %(message)s",
    )
    if len(sys.argv) > 1 and sys.argv[1] == "deploy":
        deploy()
    else:
        etl_flow()
