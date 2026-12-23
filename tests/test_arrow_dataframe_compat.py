"""Regression: Streamlit's dataframe renderer requires compatible NumPy and PyArrow."""

import pandas as pd
import pyarrow as pa


def test_admin_dashboard_dataframe_can_convert_to_arrow() -> None:
    dataframe = pd.DataFrame({"Estatus Documental": ["Generado"]})
    styler = dataframe.style.map(lambda _: "color: orange", subset=["Estatus Documental"])

    assert "orange" in styler.to_html()
    table = pa.Table.from_pandas(dataframe, preserve_index=False)
    assert table.to_pylist() == [{"Estatus Documental": "Generado"}]
