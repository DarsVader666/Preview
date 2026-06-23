import os
import shutil

class ServicesArchiver:
    def __init__(self, target_file_entry, archive_file_entry):
        self.archive_file_entry = archive_file_entry
        self.target_file_entry = target_file_entry

    def archive(self, archive_folder_name, report_file_name):
        self.delete_archives(report_file_name)
        os.makedirs(self.archive_file_entry)
        zip_path = os.path.abspath(os.path.join(self.archive_file_entry, archive_folder_name))
        lepus_service_home = os.getcwd()
        os.chdir(os.path.dirname(self.target_file_entry))
        shutil.make_archive(zip_path, 'zip', os.path.basename(self.target_file_entry))
        os.chdir(lepus_service_home)

    def delete_archives(self, report_file_name):
        if os.path.exists(self.archive_file_entry):
            shutil.rmtree(self.archive_file_entry)
        test_report_path = os.path.join(self.target_file_entry, report_file_name)
        if os.path.exists(test_report_path):
            os.remove(test_report_path)