"""Распределение фонда премирования с учётом ограничений."""

import numpy as np
import pandas as pd
from scipy.optimize import Bounds, LinearConstraint, milp

SCALE = 10_000  # доля записывается в десятитысячных: 0,8137 -> 8137


def person_totals(rows: pd.DataFrame, cap: int) -> pd.DataFrame:
    """Начислено каждому сотруднику и начисленное с учётом предела."""
    totals = rows.groupby(["staff_id", "full_name"], as_index=False).agg(
        accrued=("amount", "sum")
    )
    totals["capped"] = totals["accrued"].clip(upper=cap)
    return totals.sort_values("full_name").reset_index(drop=True)


def best_share(capped: np.ndarray, fund: int) -> float:
    """Наибольшая доля t: каждому не меньше t от начисленного.

    Переменные: выплаты y_1 ... y_n и доля t (последняя переменная).
    """
    amounts = np.asarray(capped, dtype=float)
    n = len(amounts)

    if n == 0 or amounts.sum() == 0:
        return 0.0
    if (amounts < 0).any() or fund < 0:
        raise ValueError("Начисления и фонд не могут быть отрицательными")

    # -y_i + capped_i * t <= 0
    lower_bound = np.column_stack((-np.eye(n), amounts))

    # y_i <= capped_i
    upper_bound = np.column_stack((np.eye(n), np.zeros(n)))

    # sum(y_i) <= fund
    fund_constraint = np.append(np.ones(n), 0.0).reshape(1, -1)

    matrix = np.vstack((lower_bound, upper_bound, fund_constraint))
    upper = np.concatenate((np.zeros(n), amounts, [fund]))

    result = milp(
        c=np.append(np.zeros(n), -1.0),
        integrality=np.zeros(n + 1, dtype=int),
        bounds=Bounds(
            np.zeros(n + 1),
            np.append(amounts, 1.0),
        ),
        constraints=LinearConstraint(matrix, -np.inf, upper),
    )

    if not result.success or result.x is None:
        raise RuntimeError(f"Не удалось распределить фонд: {result.message}")

    # Округляем долю вниз до четырёх знаков после запятой.
    units = int(np.floor(result.x[-1] * SCALE + 1e-8))
    return units / SCALE


def payments(totals: pd.DataFrame, share: float, fund: int) -> pd.DataFrame:
    """Выплаты: доля в десятитысячных, дробная часть рубля отбрасывается."""
    if not 0 <= share <= 1:
        raise ValueError("Доля должна находиться в диапазоне от 0 до 1")

    result = totals.copy()
    share_units = round(share * SCALE)

    result["share"] = share
    result["paid"] = result["capped"].astype("int64") * share_units // SCALE

    if result["paid"].sum() > fund:
        raise ValueError("Сумма выплат превышает фонд")

    return result


def best_share_min(capped: np.ndarray, fund: int, min_payment: int) -> float:
    """Максимальная общая доля с учётом минимальной выплаты сотруднику."""
    amounts = np.asarray(capped, dtype=float)
    n = len(amounts)

    if n == 0 or amounts.sum() == 0:
        return 0.0
    if (amounts < 0).any() or fund < 0 or min_payment < 0:
        raise ValueError(
            "Начисления, фонд и минимум не могут быть отрицательными"
        )

    minimums = np.minimum(amounts, min_payment)

    if minimums.sum() > fund:
        raise ValueError("Фонда недостаточно для минимальных выплат")

    # -y_i + capped_i * t <= 0
    proportional = np.column_stack((-np.eye(n), amounts))

    # -y_i <= -minimum_i
    minimum_constraint = np.column_stack((-np.eye(n), np.zeros(n)))

    # y_i <= capped_i
    upper_bound = np.column_stack((np.eye(n), np.zeros(n)))

    # sum(y_i) <= fund
    fund_constraint = np.append(np.ones(n), 0.0).reshape(1, -1)

    matrix = np.vstack(
        (proportional, minimum_constraint, upper_bound, fund_constraint)
    )
    upper = np.concatenate((np.zeros(n), -minimums, amounts, [fund]))

    result = milp(
        c=np.append(np.zeros(n), -1.0),
        integrality=np.zeros(n + 1, dtype=int),
        bounds=Bounds(
            np.zeros(n + 1),
            np.append(amounts, 1.0),
        ),
        constraints=LinearConstraint(matrix, -np.inf, upper),
    )

    if not result.success or result.x is None:
        raise RuntimeError(f"Не удалось распределить фонд: {result.message}")

    units = int(np.floor(result.x[-1] * SCALE + 1e-8))
    return units / SCALE


def payments_min(
    totals: pd.DataFrame,
    share: float,
    fund: int,
    min_payment: int,
) -> pd.DataFrame:
    """Выплаты с учётом пропорциональной и минимальной частей."""
    if not 0 <= share <= 1:
        raise ValueError("Доля должна находиться в диапазоне от 0 до 1")
    if min_payment < 0:
        raise ValueError("Минимальная выплата не может быть отрицательной")

    result = totals.copy()
    share_units = round(share * SCALE)

    proportional = result["capped"].astype("int64") * share_units // SCALE
    minimums = result["capped"].clip(upper=min_payment)

    result["share"] = share
    result["paid"] = np.maximum(proportional, minimums)

    if result["paid"].sum() > fund:
        raise ValueError("Сумма выплат превышает фонд")

    return result
