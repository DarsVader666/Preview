# Memory Footprint Visualization

## Running in docker

- Install [docker packages](https://docs.docker.com/engine/install/) in your system.
- Execute `bash mem_prof_viz.sh`
- Put your JSON data file into `data/`

## Usage

- (Default) With matplotlib backend on and hover_text_on off, run the code directly, and fill in your data path, then click `OK`.
- Change the parameter to choose plotly backend:

```
    plotter = MemoryFootprintPlotter(plot_backend_name='plotly', hover_text_on=False)
```

- With hover text on (Maybe poor performance):
```
    plotter = MemoryFootprintPlotter(plot_backend_name='plotly', hover_text_on=True)
```
- Use the toolbar in the graph to adjust zoom in/out, or to select which memory heap and curve to show by widgets.
