import streamlit as st
import plotly
import plotly.express as px
import pandas as pd

st.write("Plotly version:", plotly.__version__)
st.success("Plotly imported successfully!")

df = pd.DataFrame(
    {
        "Risk Level": ["Low", "Medium", "High"],
        "Count": [45, 35, 20],
    }
)

fig = px.pie(df, names="Risk Level", values="Count", title="Risk Distribution")
st.plotly_chart(fig, width="stretch")