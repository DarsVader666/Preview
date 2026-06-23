FROM jupyterhub/singleuser

# Install the required packages
# RUN conda install --yes \
#     numpy \
#     matplotlib \
#     ipywidgets \
#     ipympl \ 
#     plotly \
#     pandas \
#     mplcursors \
#     plotly_resampler

RUN pip install matplotlib ipywidgets ipympl plotly  mplcursors plotly_resampler


RUN jupyter lab --generate-config && \
    jupyter notebook --generate-config


RUN echo "c.ZMQChannelsWebsocketConnection.iopub_data_rate_limit=1.0e10" >> /home/jovyan/.jupyter/jupyter_lab_config.py && \
    echo "c.ZMQChannelsWebsocketConnection.iopub_data_rate_limit=1.0e10" >> /home/jovyan/.jupyter/jupyter_notebook_config.py

RUN echo "c.ZMQChannelsWebsocketConnection.iopub_msg_rate_limit=1.0e7" >> /home/jovyan/.jupyter/jupyter_lab_config.py && \
    echo "c.ZMQChannelsWebsocketConnection.iopub_msg_rate_limit=1.0e7" >> /home/jovyan/.jupyter/jupyter_notebook_config.py

RUN echo "c.ZMQChannelsWebsocketConnection.rate_limit_window=1.0e3" >> /home/jovyan/.jupyter/jupyter_lab_config.py && \
    echo "c.ZMQChannelsWebsocketConnection.rate_limit_window=1.0e3" >> /home/jovyan/.jupyter/jupyter_notebook_config.py

RUN echo "c.ServerApp.tornado_settings = {\"websocket_max_message_size\": 500 * 1024 * 1024}" >> /home/jovyan/.jupyter/jupyter_lab_config.py && \
    echo "c.ServerApp.tornado_settings = {\"websocket_max_message_size\": 500 * 1024 * 1024}" >> /home/jovyan/.jupyter/jupyter_notebook_config.py

RUN echo "c.ServerApp.token = ''" >> /home/jovyan/.jupyter/jupyter_lab_config.py && \
    echo "c.ServerApp.token = ''" >> /home/jovyan/.jupyter/jupyter_notebook_config.py

RUN echo "c.ServerApp.password = ''" >> /home/jovyan/.jupyter/jupyter_lab_config.py && \
    echo "c.ServerApp.password = ''" >> /home/jovyan/.jupyter/jupyter_notebook_config.py

RUN echo "c.ServerApp.open_browser = True" >> /home/jovyan/.jupyter/jupyter_lab_config.py && \
    echo "c.ServerApp.open_browser = True" >> /home/jovyan/.jupyter/jupyter_notebook_config.py
