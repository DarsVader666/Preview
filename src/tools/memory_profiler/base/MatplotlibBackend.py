import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter
import mplcursors


class MatplotlibBackend:
    def __init__(self, hover_text_on=False):
        self.hover_text_on = hover_text_on
        self.devices = []

    def memory_formatter(self, x, pos):
        for unit in ["B", "KB", "MB"]:
            if x < 1024.0:
                return f"{x:.2f} {unit}"
            x /= 1024.0
        return f"{x:.2f} GB"

    def get_boundary(self, x_values, frame_gid_dict, left_frame, right_frame, mode):
        if mode == "gid":
            left_boundary = frame_gid_dict[left_frame]
            right_boundary = frame_gid_dict[right_frame]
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
        plt.close("all")
        fig, ax = plt.subplots(figsize=(10, 5))
        fig.canvas.layout.width = "100%"
        fig.canvas.header_visible = False
        # Change the toolbar position
        fig.canvas.toolbar_position = "top"
        # Select dataset according to x-axis unit
        frame_gid_dict = self.devices[device].frame_gid_dict
        if select_boundary == "gid":
            plot_dataset = self.devices[device].datasets_gid
            hover_texts = self.devices[device].hover_texts_gid
        else:
            plot_dataset = self.devices[device].datasets_frameid
            hover_texts = self.devices[device].hover_texts_frameid
        x_values = plot_dataset[dataset]["x"]
        if len(x_values) == 0:
            return

        # Slice range
        left_frame, right_frame = slider
        if right_frame <= 0 or left_frame < 0 or len(frame_gid_dict) == 0:
            left_index, right_index = 0, len(x_values) - 1
        else:
            left_index, right_index = self.get_boundary(
                x_values, frame_gid_dict, left_frame, right_frame, mode=select_boundary
            )

        # Define a dictionary to map dataset keys to colors and labels
        dataset_info = {
            "y1": {"color": "g", "label": "mem_alloc", "show": show_y1},
            "y2": {"color": "r", "label": "image_bound_size", "show": show_y2},
            "y3": {"color": "b", "label": "buffer_bound_size", "show": show_y3},
            "y4": {"color": "y", "label": "as_bound_size", "show": show_y4},
            "y5": {"color": "c", "label": "tlas_bound_size", "show": show_y5},
            "y6": {"color": "m", "label": "blas_bound_size", "show": show_y6},
            "y7": {"color": "k", "label": "scrt_buf_bound_size", "show": show_y7},
            "y8": {"color": "#FFA500", "label": "omm_mem_size", "show": show_y8},
            "y9": {"color": "#00CED1", "label": "omm_scrt_buf_size", "show": show_y9},
            "y10": {"color": "#8A2BE2", "label": "total_as_mem_size", "show": show_y10},
            "y11": {"color": "#FF69B4", "label": "total_omm_mem_size", "show": show_y11},
            "y12": {"color": "#228B22", "label": "total_rt_mem_size", "show": show_y12},
        }

        # Iterate over each dataset and plot if show is True
        for key, info in dataset_info.items():
            if info["show"]:
                ax.plot(
                    x_values[left_index : right_index + 1],
                    plot_dataset[dataset][key][left_index : right_index + 1],
                    label=info["label"],
                    color=info["color"],
                )

        # Vertical lines to split frames
        if select_boundary == "gid" and show_y13 and len(frame_gid_dict.keys()) != 0:
            ax.vlines(
                (
                    list(
                        frame_gid_dict[frame]
                        for frame in range(
                            left_frame,
                            min(right_frame, max(frame_gid_dict.keys())) + 1,
                        )
                    )
                ),
                ymin=ax.get_ylim()[0],
                ymax=ax.get_ylim()[1],
                label="frame_boundary",
                color="m",
                linestyles="dashed",
            )

        if self.hover_text_on:
            crs = mplcursors.cursor(ax, hover=True)
            crs.connect(
                "add",
                lambda sel: sel.annotation.set_text(
                    "{}".format(
                        hover_texts[dataset][
                            int(
                                format(
                                    sel.index + left_frame - 1,
                                    ".0f",
                                )
                            )
                        ]
                    )
                ),
            )
        ax.set_xlabel(select_boundary)
        ax.set_ylabel("Size Value")
        ax.legend(loc="upper left", bbox_to_anchor=(1, 1))
        plt.subplots_adjust(right=0.7)
        ax.grid(True)
        ax.set_title("Memory Footprint Over Time")
        # Set the custom formatter for the y-axis
        ax.yaxis.set_major_formatter(FuncFormatter(self.memory_formatter))
        plt.show()
