from abc import ABC, abstractmethod


class TrainingAdapter(ABC):
    strategy: str = ""

    @abstractmethod
    def validate_environment(self, config: dict) -> dict:
        ...

    @abstractmethod
    def validate_dataset(self, snapshot_path: str, config: dict) -> dict:
        ...

    @abstractmethod
    def estimate_resources(self, snapshot_path: str, config: dict) -> dict:
        ...

    @abstractmethod
    def train(self, snapshot_path: str, output_dir: str, config: dict, progress_callback=None) -> dict:
        ...

    @abstractmethod
    def evaluate(self, artifact_path: str, test_path: str, config: dict) -> dict:
        ...

    @abstractmethod
    def package_artifact(self, output_dir: str, config: dict) -> dict:
        ...
