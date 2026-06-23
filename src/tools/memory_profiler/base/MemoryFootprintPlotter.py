import os
import json
import gzip
from collections import defaultdict
from PlotlyBackend import PlotlyBackend
from MatplotlibBackend import MatplotlibBackend
from ipywidgets import (
    interactive_output,
    Dropdown,
    Checkbox,
    HBox,
    VBox,
    Text,
    Button,
    Layout,
    Output,
    RadioButtons,
    IntRangeSlider,
    Label,
)
from IPython.display import display, clear_output

class MemoryFootprintPlotter:
    class DeviceInfo:
        def __init__(self):
            self.datasets_gid = {}
            self.datasets_frameid = {}
            self.heap_properties = {}
            self.gid_frame_dict = {}
            self.frame_gid_dict = {}
            self.hover_texts_gid = {}
            self.hover_texts_frameid = {}

    def __init__(self, plot_backend_name="matplotlib", hover_text_on=False):
        self.plot_backend_name = plot_backend_name
        self.hover_text_on = hover_text_on
        self.curr_dir = os.getcwd()
        self.init_values()
        self.load_input_widgets()
        # Load backend
        if plot_backend_name == "matplotlib":
            self.plot_backend = MatplotlibBackend(hover_text_on=self.hover_text_on)
        elif plot_backend_name == "plotly":
            self.plot_backend = PlotlyBackend(hover_text_on=self.hover_text_on)
        else:
            raise Exception("Unsupported plotting backend.")

    def init_values(self):
        self.devices = defaultdict(self.DeviceInfo)
        self.curr_device = None

    def generate_graph(self, b):
        with self.output:
            # Clear precious output and data
            self.init_values()
            clear_output()
            self.load_data()
            # Set default info
            self.curr_device = list(self.devices.keys())[0]
            self.curr_heap = list(self.devices[self.curr_device].datasets_gid.keys())[0]
            self.show_graph()

    def load_input_widgets(self):
        self.file_path_widget = Text(
            value="data/memory_footprint.json.gz",
            placeholder="",
            description="JSON file path:",
            disable=False,
            style={"description_width": "initial"},
            layout=Layout(width="500px"),
        )
        self.generate_widget = Button(
            description="OK",
            disabled=False,
            button_style="",
            tooltip="Generate graph",
            icon="check",
        )
        self.generate_widget.on_click(self.generate_graph)
        self.output = Output()
        hbox = HBox([self.file_path_widget, self.generate_widget])
        display(hbox, self.output)

    def open_file(self):
        filepath = os.path.join(self.curr_dir, "../", self.file_path_widget.value)
        # Check if the file is compressed with gzip
        with open(filepath, "rb") as f:
            if f.read(2) == b"\x1f\x8b":  # gzip magic number
                f.seek(0)
                with gzip.open(filepath, "r") as f_gz:
                    data = json.load(f_gz)
            else:
                f.seek(0)
                data = json.load(f)
        return data

    def load_data(self):
        data = self.open_file()
        device_names = []
        dev_infos = []
        for device_name, dev_info in data["devices"].items():
            # Save device names
            device_names.append(device_name)
            dev_infos.append(dev_info)

        for device, dev_info in zip(device_names, dev_infos):
            # Get vkQueuePresent gid in JSON
            if "gid_to_frameid" in dev_info.keys():
                self.devices[device].gid_frame_info = dev_info["gid_to_frameid"]
                self.devices[device].gid_frame_dict = {
                    int(k): int(v)
                    for k, v in self.devices[device].gid_frame_info.items()
                }
                self.devices[device].frame_gid_dict = {
                    int(v): int(k)
                    for k, v in self.devices[device].gid_frame_info.items()
                }
            
            # Get heap properties
            if "heapid_to_properties" in dev_info.keys():
                for heap, properties in dev_info["heapid_to_properties"].items():
                    formatted_heap = f"{int(heap):02}"
                    heap_name = "heap_{}_memory_footprint".format(formatted_heap)
                    # Simplify the property name
                    self.devices[device].heap_properties[heap_name] = (
                        properties.replace("VK_MEMORY_PROPERTY_", "").replace(
                            "_BIT", ""
                        )
                    )

            # Get heap data
            for key, value in dev_info.items():
                # Skip empty data
                if (
                    not value
                    or key == "heapid_to_properties"
                    or key == "gid_to_frameid"
                ):
                    continue
                else:
                    for heap_flag, heap_footprint in value.items():
                        sorted_data = sorted(heap_footprint["gid_footprints"], key=lambda x: x["gid"])
                        (
                            self.devices[device].datasets_gid[heap_flag],
                            self.devices[device].hover_texts_gid[heap_flag],
                        ) = self.extract_data(device, sorted_data, key="gid")
                        if "gid_to_frameid" in dev_info.keys():
                            (
                                self.devices[device].datasets_frameid[heap_flag],
                                self.devices[device].hover_texts_frameid[heap_flag],
                            ) = self.extract_data(device, sorted_data, key="frame_id")

    def extract_data(self, device, sorted_data, key="gid"):
        dataset = {
            "x": [],
            "y1": [],
            "y2": [],
            "y3": [],
            "y4": [],
            "y5": [],
            "y6": [],
            "y7": [],
            "y8": [],
            "y9": [],
            "y10": [],  # total_as_mem_size
            "y11": [],  # total_omm_mem_size
            "y12": [],  # total_rt_mem_size
        }
        hover_text = []

        for entry in sorted_data:
            if key == "gid" or (
                key == "frame_id" and entry["api_name"] == "vkQueuePresentKHR"
            ):
                x_value = (
                    entry["gid"]
                    if key == "gid"
                    else self.devices[device].gid_frame_dict[entry["gid"]]
                )
                dataset["x"].append(x_value)
                dataset["y1"].append(entry["total_alloc_mem_size"])
                dataset["y2"].append(entry["total_bound_img_mem_size"])
                dataset["y3"].append(entry["total_bound_buf_mem_size"])
                dataset["y4"].append(entry["total_bound_as_mem_size"])
                dataset["y5"].append(entry["total_bound_tlas_size"])
                dataset["y6"].append(entry["total_bound_blas_size"])
                dataset["y7"].append(entry["total_bound_scrt_buf_size"])
                dataset["y8"].append(entry.get("total_bound_omm_mem_size", 0))
                dataset["y9"].append(entry.get("total_bound_omm_scrt_buf_size", 0))
                # Calculate total_as_mem_size
                as_bound = entry["total_bound_as_mem_size"]
                scrt_buf_bound = entry["total_bound_scrt_buf_size"]
                entry["total_as_mem_size"] = as_bound + scrt_buf_bound
                dataset["y10"].append(entry["total_as_mem_size"])
                # Calculate total_omm_mem_size
                omm_mem = entry.get("total_bound_omm_mem_size", 0)
                omm_scrt = entry.get("total_bound_omm_scrt_buf_size", 0)
                entry["total_omm_mem_size"] = omm_mem + omm_scrt
                dataset["y11"].append(entry["total_omm_mem_size"])
                # Calculate total_rt_mem_size
                entry["total_rt_mem_size"] = entry["total_as_mem_size"] + entry["total_omm_mem_size"]
                dataset["y12"].append(entry["total_rt_mem_size"])
                
                if entry["gid"] in self.devices[device].gid_frame_dict:
                    entry["frame"] = self.devices[device].gid_frame_dict[entry["gid"]]
                
                hover = json.dumps(entry, indent=2)
                
                if self.plot_backend_name == "plotly":
                    hover = hover.replace("\n", "<br>")
                
                hover_text.append(hover)

        return dataset, hover_text

    def update_heap(self, change):
        self.curr_heap = change.new
        
        if self.curr_heap in self.devices[self.curr_device].heap_properties.keys():
            self.properties_label.value = self.devices[
                self.curr_device
            ].heap_properties[self.curr_heap]
        
        else:
            self.properties_label.value = ""

    def update_device(self, change):
        self.curr_device = self.dropdown_dev_names.value
        with self.output:
            if self.devices[self.curr_device].frame_gid_dict:
                self.slider.disabled = True
                self.slider.max = max(
                    self.devices[self.curr_device].frame_gid_dict.keys()
                )
                self.slider.min = min(
                    self.devices[self.curr_device].frame_gid_dict.keys()
                )
                self.slider.value = [self.slider.min, self.slider.max]
                self.slider.disabled = False
                self.slider_label.value = "Frame range({}-{}): ".format(
                    self.slider.min, self.slider.max
                )
                self.radiobutton.options = ["gid", "frame"]
            else:
                self.slider.disabled = True
                self.radiobutton.options = ["gid"]
                self.slider_label.value = "Frame range N/A"
                self.slider.min = -1
                self.slider.max = -1  # The order can't be changed.
                self.slider.value = [-1, -1]
            self.dropdown_heap.options = self.devices[self.curr_device].datasets_gid.keys()
            self.dropdown_heap.value = self.curr_heap
            if self.curr_heap in self.devices[self.curr_device].heap_properties.keys():
                self.properties_label.value = self.devices[
                    self.curr_device
                ].heap_properties[self.curr_heap]
            else:
                self.properties_label.value = ""

    def show_graph(self):
        device = self.curr_device
        # Checkbox
        self.checkbox_y1 = Checkbox(value=True, description="mem_alloc")
        self.checkbox_y2 = Checkbox(value=True, description="image_bound_size")
        self.checkbox_y3 = Checkbox(value=True, description="buffer_bound_size")
        self.checkbox_y4 = Checkbox(value=False, description="as_bound_size")
        self.checkbox_y5 = Checkbox(value=False, description="tlas_bound_size")
        self.checkbox_y6 = Checkbox(value=False, description="blas_bound_size")
        self.checkbox_y7 = Checkbox(value=False, description="scrt_buf_bound_size")
        self.checkbox_y8 = Checkbox(value=False, description="omm_mem_size")
        self.checkbox_y9 = Checkbox(value=False, description="omm_scrt_buf_size")
        self.checkbox_y10 = Checkbox(value=True, description="total_as_mem_size")
        self.checkbox_y11 = Checkbox(value=True, description="total_omm_mem_size")
        self.checkbox_y12 = Checkbox(value=True, description="total_rt_mem_size")
        self.checkbox_y13 = Checkbox(value=False, description="frame_boundary")
        self.checkboxes = VBox(
            [
                self.checkbox_y1,
                self.checkbox_y2,
                self.checkbox_y3,
                self.checkbox_y4,
                self.checkbox_y5,
                self.checkbox_y6,
                self.checkbox_y7,
                self.checkbox_y8,
                self.checkbox_y9,
                self.checkbox_y10,
                self.checkbox_y11,
                self.checkbox_y12,
                self.checkbox_y13,
            ]
        )
        self.dropdown_heap = Dropdown(
            options=self.devices[self.curr_device].datasets_gid.keys(),
            description="Dataset:",
            value=self.curr_heap,
        )
        self.dropdown_heap.observe(self.update_heap, names="value")
        # Dropdown
        self.dropdown_dev_names = Dropdown(
            options=self.devices.keys(),
            description="Device:",
            value=self.curr_device,
        )
        self.dropdown_dev_names.observe(self.update_device, names="value")
        self.radiobutton = RadioButtons(
            options=(
                ["gid", "frame"] if self.devices[device].frame_gid_dict else ["gid"]
            ),
            value="gid",
            layout={"width": "max-content"},
            description="Plot boundary:",
            disabled=False,
        )
        if self.curr_heap in self.devices[device].heap_properties.keys():
            self.properties_label = Label(
                value=(self.devices[device].heap_properties[self.curr_heap]),
                layout=Layout(border="1px solid #ddd"),
            )
        else:
            self.properties_label = Label(
                value="",
                layout=Layout(border="1px solid #ddd"),
            )
        # Setup plot data for backend
        self.plot_backend.devices = self.devices
        plot_lines = self.plot_backend.plot_lines
        # Slider
        if self.devices[device].frame_gid_dict:
            frame_min = min(self.devices[device].frame_gid_dict.keys())
            frame_max = max(self.devices[device].frame_gid_dict.keys())
            self.slider = IntRangeSlider(
                value=[frame_min, frame_max],
                min=frame_min,
                max=frame_max,
                description="",
                disabled=False,
                continuous_update=False,
                orientation="horizontal",
                readout=True,
                readout_format="d",
                layout=Layout(width="350px"),
            )
            self.slider_label = Label(
                "Frame range({}-{}): ".format(frame_min, frame_max)
            )
            self.label_slider_vbox = HBox([self.slider_label, self.slider])
            check_and_radio = HBox(
                [self.checkboxes, VBox([self.label_slider_vbox, self.radiobutton])]
            )
        else:
            self.slider = IntRangeSlider(
                value=[-1, -1],
                min=-1,
                max=-1,
                description="",
                disabled=True,
                continuous_update=False,
                orientation="horizontal",
                readout=True,
                readout_format="d",
                layout=Layout(width="350px"),
            )
            self.slider_label = Label("Frame range N/A")
            self.label_slider_vbox = HBox([self.slider_label, self.slider])
            check_and_radio = HBox(
                [self.checkboxes, VBox([self.label_slider_vbox, self.radiobutton])]
            )
        self.interactive_plot = interactive_output(
            plot_lines,
            {
                "device": self.dropdown_dev_names,
                "dataset": self.dropdown_heap,
                "show_y1": self.checkbox_y1,
                "show_y2": self.checkbox_y2,
                "show_y3": self.checkbox_y3,
                "show_y4": self.checkbox_y4,
                "show_y5": self.checkbox_y5,
                "show_y6": self.checkbox_y6,
                "show_y7": self.checkbox_y7,
                "show_y8": self.checkbox_y8,
                "show_y9": self.checkbox_y9,
                "show_y10": self.checkbox_y10,
                "show_y11": self.checkbox_y11,
                "show_y12": self.checkbox_y12,
                "show_y13": self.checkbox_y13,
                "select_boundary": self.radiobutton,
                "slider": self.slider,
            },
        )
        result_output = VBox(
            [HBox([self.dropdown_heap, self.properties_label]), check_and_radio]
        )
        display(
            self.dropdown_dev_names,
            result_output,
            self.interactive_plot,
        )

plotter = MemoryFootprintPlotter(plot_backend_name='plotly', hover_text_on=True)
plotter.generate_graph(0)