"""Nested-CV experiment runner with MLflow logging (addendum §8.4, §2.2).

``run_experiment(config)`` executes nested CV with the reference Cox model and
logs params, metrics and artifacts to MLflow (tracking URI from ``MLFLOW_TRACKING_URI``,
default ``./mlruns``), then writes a model card via :mod:`modelcards` with every
metric's ``mlflow_run_id`` filled from the active run.

Config (dict or YAML path) keys::

    manifest: <path to cohort_manifest.csv>
    features: <path to feature table csv>   # patient_id + feature columns + time/event
    feature_columns: [..]                    # optional; else all numeric minus metadata
    time_col: overall_survival_months
    event_col: overall_survival_event
    split: {by: patient|site, outer: 5, inner: 3, seed: 0}
    eval:  {horizons: [12,36,60], n_boot: 1000, min_subgroup_patients: 20,
            min_subgroup_events: 5}
    model: {penaliser: 0.1, min_epv: 10}
    cohort_id: <str>
    model_card: <output path yaml>
    experiment_name: <mlflow experiment>

No number is fabricated: every metric comes from this logged run.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

import mlflow
import numpy as np
import pandas as pd
import yaml
from modelcards.card import Calibration, Metric, ModelCard, Subgroup

from riskops import metrics as mt
from riskops.manifest import audit_availability, load_manifest
from riskops.models import MIN_EVENTS_PER_VARIABLE, ReferenceCoxModel
from riskops.splits import assert_no_post_index_inputs, nested_cv_indices

_METADATA = {"patient_id", "site_id", "cohort_id", "case_id", "feature_date",
             "index_date", "diagnosis_date", "baseline_image_date"}


def _checksum(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _resolve(config: dict | str | Path) -> dict:
    if isinstance(config, dict):
        return config
    return yaml.safe_load(Path(config).read_text(encoding="utf-8"))


def _feature_columns(features: pd.DataFrame, cfg: dict,
                     time_col: str, event_col: str) -> list[str]:
    if cfg.get("feature_columns"):
        return list(cfg["feature_columns"])
    cols = []
    for c in features.columns:
        if c in _METADATA or c in (time_col, event_col):
            continue
        if pd.api.types.is_numeric_dtype(features[c]):
            cols.append(c)
    return cols


def _tune_penaliser(outer_train: pd.DataFrame, inner_splits: list[dict],
                    feature_cols: list[str], time_col: str, event_col: str,
                    candidates: list[float], min_epv: int) -> float:
    """Pick the penaliser with the best mean inner-fold C-index."""
    best_pen, best_score = candidates[0], -np.inf
    time_all = outer_train[time_col].to_numpy()
    event_all = outer_train[event_col].to_numpy()
    for pen in candidates:
        scores = []
        for split in inner_splits:
            tr, te = split
            if len(te) < 3 or len(np.unique(event_all[te])) < 2:
                continue
            model = ReferenceCoxModel(penaliser=pen, min_epv=min_epv)
            model.fit(outer_train.iloc[tr][feature_cols], time_all[tr], event_all[tr])
            risk = model.predict_risk(outer_train.iloc[te][feature_cols])
            scores.append(mt.harrell_c_index(time_all[te], event_all[te], risk))
        if scores and float(np.mean(scores)) > best_score:
            best_score, best_pen = float(np.mean(scores)), pen
    return best_pen


def run_experiment(config: dict | str | Path, tracking_uri: str | None = None) -> dict:
    """Run nested CV for the reference model; log to MLflow; write a model card.

    ``tracking_uri`` overrides ``MLFLOW_TRACKING_URI`` (default ``./mlruns``). The
    caller is responsible for any MLflow environment setup (e.g. the file-store
    opt-out); this function only resolves/mkdirs a local tracking path.
    """
    cfg = _resolve(config)
    manifest_path = Path(cfg["manifest"])
    features_path = Path(cfg["features"])
    time_col = cfg.get("time_col", "overall_survival_months")
    event_col = cfg.get("event_col", "overall_survival_event")
    split_cfg = cfg.get("split", {})
    eval_cfg = cfg.get("eval", {})
    model_cfg = cfg.get("model", {})
    by = split_cfg.get("by", "patient")
    outer = int(split_cfg.get("outer", 5))
    inner = int(split_cfg.get("inner", 3))
    seed = int(split_cfg.get("seed", 0))
    horizons = tuple(float(h) for h in eval_cfg.get("horizons", mt.DEFAULT_HORIZONS_MONTHS))
    n_boot = int(eval_cfg.get("n_boot", mt.DEFAULT_N_BOOT))
    min_patients = int(eval_cfg.get("min_subgroup_patients", mt.MIN_SUBGROUP_PATIENTS))
    min_events = int(eval_cfg.get("min_subgroup_events", mt.MIN_SUBGROUP_EVENTS))
    candidates = list(model_cfg.get("penaliser_candidates", [0.01, 0.1, 1.0]))
    min_epv = int(model_cfg.get("min_epv", MIN_EVENTS_PER_VARIABLE))

    # 1. Frozen manifest + availability audit (computed, never predeclared).
    manifest = load_manifest(manifest_path)
    audit = audit_availability(manifest)

    # 2. Feature table + timing guard (no post-index inputs).
    features = pd.read_csv(features_path)
    assert_no_post_index_inputs(features)
    feature_cols = _feature_columns(features, cfg, time_col, event_col)
    features = features.dropna(subset=[time_col, event_col]).reset_index(drop=True)

    # 3. Nested CV: tune inner, fit outer-train, predict outer-test (OOF risk +
    #    OOF survival S(h|x) from each fold's model, preprocessing fit on train only).
    splits = nested_cv_indices(features, outer=outer, inner=inner, seed=seed, by=by)
    n_h = len(horizons)
    oof = np.full(len(features), np.nan)
    oof_surv = np.full((n_h, len(features)), np.nan)
    time_all = features[time_col].to_numpy()
    event_all = features[event_col].to_numpy()
    for fold in splits:
        tr, te = fold["train"], fold["test"]
        if len(te) == 0:
            continue
        outer_train = fold["outer_train_frame"]
        pen = _tune_penaliser(outer_train, fold["inner"], feature_cols, time_col,
                              event_col, candidates, min_epv)
        model = ReferenceCoxModel(penaliser=pen, min_epv=min_epv)
        model.fit(outer_train[feature_cols], time_all[tr], event_all[tr])
        test_x = features.iloc[te][feature_cols]
        oof[te] = model.predict_risk(test_x)
        oof_surv[:, te] = model.predict_survival(test_x, horizons)
    keep = ~np.isnan(oof)
    oof, t_k, e_k = oof[keep], time_all[keep], event_all[keep]
    surv_k = oof_surv[:, keep]  # (n_horizons, n_scored)
    oof_df = features.loc[keep, ["patient_id"]].copy()
    oof_df["risk"] = oof
    oof_df["time"] = t_k
    oof_df["event"] = e_k
    if "site_id" in features.columns:
        oof_df["site_id"] = features.loc[keep, "site_id"].to_numpy()

    # 4. Metrics (all from this run). Brier/calibration use the model's own
    #    survival probability S(h|x) (no logistic map of the hazard score).
    c_index = mt.harrell_c_index(t_k, e_k, oof)
    uno = {h: mt.uno_c_at(t_k, e_k, oof, h) for h in horizons}
    auc = mt.time_dependent_auc(t_k, e_k, oof, horizons)
    brier = {h: mt.ipcw_brier(t_k, e_k, surv_k[i], h) for i, h in enumerate(horizons)}
    calib = {h: mt.calibration_at_horizon(t_k, e_k, 1.0 - surv_k[i], h)
             for i, h in enumerate(horizons)}
    ci = mt.patient_bootstrap_ci(oof_df, lambda d: mt.harrell_c_index(
        d["time"].to_numpy(), d["event"].to_numpy(), d["risk"].to_numpy()),
        n_boot=n_boot, seed=seed)
    subgroups = mt.subgroup_table(
        oof_df.assign(event=e_k),
        lambda d: mt.harrell_c_index(d["time"].to_numpy(), d["event"].to_numpy(),
                                     d["risk"].to_numpy()),
        group_col="site_id" if "site_id" in oof_df.columns else "patient_id",
        min_patients=min_patients, min_events=min_events,
    )

    # 5. Log to MLflow.
    tracking_uri = tracking_uri or os.environ.get("MLFLOW_TRACKING_URI", "./mlruns")
    if "://" not in tracking_uri:
        local = Path(tracking_uri).resolve()
        local.mkdir(parents=True, exist_ok=True)
        tracking_uri = str(local)
    mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment(cfg.get("experiment_name", "p6-hcc-risk"))
    with mlflow.start_run() as run:
        run_id = run.info.run_id
        mlflow.set_tags({"engine": "P6", "split_protocol": by,
                         "cohort_id": cfg.get("cohort_id", manifest_path.stem)})
        mlflow.log_params({"by": by, "outer": outer, "inner": inner, "seed": seed,
                           "n_features": len(feature_cols), "min_epv": min_epv,
                           "n_eligible": audit.n_eligible})
        mlflow.log_metrics({"c_index": c_index,
                            **{f"uno_c_{int(h)}m": v for h, v in uno.items()},
                            **{f"auc_{int(h)}m": v for h, v in auc.items()},
                            **{f"ipcw_brier_{int(h)}m": v for h, v in brier.items()},
                            **{f"calib_slope_{int(h)}m": (calib[h]["slope"] or np.nan)
                               for h in horizons},
                            **{f"calib_intercept_{int(h)}m": (calib[h]["intercept"] or np.nan)
                               for h in horizons},
                            "c_index_ci_low": ci["low"] or np.nan,
                            "c_index_ci_high": ci["high"] or np.nan})
        oof_path = Path(cfg.get("oof_output", "oof_predictions.csv"))
        oof_path.parent.mkdir(parents=True, exist_ok=True)
        oof_df.to_csv(oof_path, index=False)
        mlflow.log_artifact(str(oof_path))

    # 6. Model card (addendum §2.2) -- every metric carries this run id.
    metric_rows = [Metric(name="c_index", value=c_index, mlflow_run_id=run_id)]
    for h in horizons:
        metric_rows.append(Metric(name=f"uno_c_{int(h)}m", value=uno[h],
                                  mlflow_run_id=run_id))
        metric_rows.append(Metric(name=f"ipcw_brier_{int(h)}m", value=brier[h],
                                  mlflow_run_id=run_id))
    card = ModelCard(
        name=cfg.get("name", "p6-reference-cox"),
        version=cfg.get("version", "0.1"),
        task="survival",
        engine="P6",
        cohort=cfg.get("cohort_id", manifest_path.stem),
        dataset_manifest=str(manifest_path),
        dataset_checksum=_checksum(manifest_path),
        split_protocol=by,
        metrics=metric_rows,
        calibration=Calibration(
            slope=calib[horizons[0]]["slope"],
            intercept=calib[horizons[0]]["intercept"],
            ipcw_brier=brier[horizons[0]],
        ),
        subgroups=[Subgroup(name=s["name"], n=s["n"], events=s["events"],
                            metric="c_index", value=s["value"]) for s in subgroups],
        limitations=("Reference Cox PH on clinical + RNA only; the tri-modal arm is "
                     "blocked until a paired WSI source is verified (addendum §8.4). "
                     "Site-held-out headline; single-institution cohorts are not "
                     "multi-site external validation."),
        intended_use="Research and decision support for HCC risk modelling.",
        research_only_disclaimer=(
            "Research and decision support only. Never diagnosis, prescribing or "
            "treatment selection."
        ),
    )
    card_path = Path(cfg.get("model_card", "model_card.yaml"))
    card_path.parent.mkdir(parents=True, exist_ok=True)
    card_path.write_text(yaml.safe_dump(card.model_dump(mode="json"),
                                        sort_keys=False), encoding="utf-8")

    return {"mlflow_run_id": run_id, "c_index": c_index, "c_index_ci": ci,
            "uno_c": uno, "auc": auc, "ipcw_brier": brier, "calibration": calib,
            "subgroups": subgroups, "audit": audit.model_dump(),
            "model_card": str(card_path), "n_scored": int(len(oof))}