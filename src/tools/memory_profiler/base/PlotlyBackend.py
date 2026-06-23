import plotly.graph_objs as go
import plotly.express as px

from plotly_resampler import register_plotly_resampler
from IPython.display import display
from plotly_resampler.aggregation import NoGapHandler


class PlotlyBackend:
    def __init__(self, hover_text_on=False):
        self.hover_text_on = hover_text_on
        self.devices = []
        register_plotly_resampler(
            mode="auto",
            default_n_shown_samples=2000,
            default_gap_handler=NoGapHandler(),
        )

    def get_max_unit(self):
        value = self.max_y_value
        for unit in ["B", "KB", "MB"]:
            if value < 1024.0:
                return unit
            value /= 1024.0
        return "GB"

    def add_trace(self, fig, x_data, y_data, line_color, name, hover_text=None):
        if hover_text:
            fig.add_trace(
                go.Scatter(
                    x=x_data,
                    y=y_data,
                    mode="lines",
                    name=name,
                    line=dict(color=line_color),
                    text=hover_text,
                    hovertemplate="%{text}<extra></extra>",
                )
            )
        else:
            fig.add_trace(
                go.Scatter(
                    x=x_data,
                    y=y_data,
                    mode="lines",
                    name=name,
                    line=dict(color=line_color),
                )
            )

    def trans_y_value_unit(self, y_data):
        times_dict = {"B": 0, "KB": 1, "MB": 2, "GB": 3}
        unit = self.get_max_unit()
        times = times_dict[unit]
        conversion_factor = 1024.0**times
        y_vals = [val / conversion_factor for val in y_data]
        return y_vals

    def get_boundary(self, x_values, frame_gid_dict, left_frame, right_frame, mode):
        if mode == "gid":
            left_boundary = (
                frame_gid_dict[left_frame] if left_frame in frame_gid_dict else None
            )
            right_boundary = (
                frame_gid_dict[right_frame] if right_frame in frame_gid_dict else None
            )
        else:
            left_boundary = left_frame
            right_boundary = right_frame

        left_index = (
            max(
                [idx for idx, x in enumerate(x_values) if x <= left_boundary],
                default=0,
            )
            if left_frame > 1
            else 0
        )
        right_index = (
            min(
                [idx for idx, x in enumerate(x_values) if x >= right_boundary],
                default=len(x_values) - 1,
            )
            if right_frame > 1 and right_frame < max(frame_gid_dict.keys())
            else len(x_values) - 1
        )
        return left_index, right_index

    def plot_lines(
        self,
        device,
        dataset,
        show_y1,
        show_y2,
        show_y3,
        show_y4,
        show_y5,
        show_y6,
        show_y7,
        show_y8,
        show_y9,
        show_y10,
        show_y11,
        show_y12,
        show_y13,
        select_boundary,
        slider,
    ):

        if select_boundary == "gid":
            plot_dataset = self.devices[device].datasets_gid
            hover_texts = self.devices[device].hover_texts_gid
        else:
            plot_dataset = self.devices[device].datasets_frameid
            hover_texts = self.devices[device].hover_texts_frameid
        frame_gid_dict = self.devices[device].frame_gid_dict

        if dataset not in plot_dataset:
            return
        # Slice range
        x_values = plot_dataset[dataset]["x"]
        if len(x_values) == 0:
            return

        left_frame, right_frame = slider
        if right_frame < 0:
            left_index, right_index = 0, max(x_values)
        else:
            left_index, right_index = self.get_boundary(
                x_values, frame_gid_dict, left_frame, right_frame, mode=select_boundary
            )
        if left_index == None or right_index == None:
            return
        max_y_values = []
        for i, show_y in enumerate([show_y1, show_y2, show_y3, show_y4, show_y5, show_y6, show_y7]):
            if show_y:
                max_y_values.append(
                    max(
                        plot_dataset[dataset][f"y{i+1}"][left_index : right_index + 1],
                        default=-1,
                    )
                )
        self.max_y_value = max(max_y_values, default=-1)
        if self.max_y_value < 0:
            return

        fig = go.Figure()

        x_data = plot_dataset[dataset]["x"][left_index : right_index + 1]
        line_colors = [
            "green", "red", "blue", "yellow", "cyan", "magenta", "black",
            "#FFA500", "#00CED1", "#8A2BE2", "#FF69B4", "#FF4500",
        ]
        dataset_info = {
            "y1": {"label": "mem_alloc", "show": show_y1, "color": line_colors[0]},
            "y2": {"label": "image_bound_size", "show": show_y2, "color": line_colors[1]},
            "y3": {"label": "buffer_bound_size", "show": show_y3, "color": line_colors[2]},
            "y4": {"label": "as_bound_size", "show": show_y4, "color": line_colors[3]},
            "y5": {"label": "tlas_bound_size", "show": show_y5, "color": line_colors[4]},
            "y6": {"label": "blas_bound_size", "show": show_y6, "color": line_colors[5]},
            "y7": {"label": "scrt_buf_bound_size", "show": show_y7, "color": line_colors[6]},
            "y8": {"label": "omm_mem_size", "show": show_y8, "color": line_colors[7]},
            "y9": {"label": "omm_scrt_buf_size", "show": show_y9, "color": line_colors[8]},
            "y10": {"label": "total_as_mem_size", "show": show_y10, "color": line_colors[9]},
            "y11": {"label": "total_omm_mem_size", "show": show_y11, "color": line_colors[10]},
            "y12": {"label": "total_rt_mem_size", "show": show_y12, "color": line_colors[11]},
        }
        for key, info in dataset_info.items():
            if info["show"]:
                self.add_trace(
                    fig,
                    x_data,
                    self.trans_y_value_unit(
                        plot_dataset[dataset][key][left_index : right_index + 1]
                    ),
                    info["color"],
                    info["label"],
                    (
                        hover_texts[dataset][left_index : right_index + 1]
                        if self.hover_text_on
                        else None
                    ),
                )

        if select_boundary == "gid" and show_y13 and len(frame_gid_dict.keys()) != 0:
            for frame in range(
                left_frame, min(right_frame, max(frame_gid_dict.keys())) + 1
            ):
                if frame == left_frame:
                    show_legend = True
                    legend_name = "frame_boundary"
                else:
                    show_legend = False
                    legend_name = None
                scale = self.trans_y_value_unit([self.max_y_value])[0]
                fig.add_trace(
                    go.Scattergl(
                        x=[frame_gid_dict[frame], frame_gid_dict[frame]],
                        y=[
                            0,
                            scale,
                        ],
                        mode="lines",
                        line=dict(color=line_colors[4], width=2, dash="dash"),
                        name=legend_name,
                        showlegend=show_legend,
                    )
                )

        # Update layout
        fig.update_layout(
            title="Memory Footprint Over Time",
            title_x=0.5,
            xaxis_title=select_boundary,
            yaxis_title="Size Value",
            height=500,
            legend=dict(orientation="v", y=1, x=1),
            colorway=px.colors.qualitative.Bold,
            xaxis=dict(tickformat=",d"),
            yaxis=dict(
                tickformat=",2f GB", ticksuffix=" {}".format(self.get_max_unit())
            ),
        )

        display(fig)
