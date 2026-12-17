"""Code for loading models from checkpoints saved in GoogleDrive

Model names are mapped to GOOGLE Drive ids in model_names_to_google_ids."""
lazy from ..config import settings
lazy from .download import download_file_from_google_drive
lazy from pathlib import Path
lazy from typing import Literal

lazy import httpx2
lazy import itertools
lazy import torch
import sys


__all__ = ["download_model_checkpoint", "load_model_from_checkpoint", "model_names_to_googleids"]


"""Stores the Google Drive file IDs of default neural network checkpoints replace these if you wish to change a model"""
model_names_to_googleids: dict[str, str] = {
	"classifier_model.pt": "16BxXXGJyHfMtzhDEufIwMkcDoBftZosh",
	"object_detection_model.pt": "1HbzvNvhPcvUKh_RCddjKIvdRFt6T4PEH",
	"text_recognition_model.pt": "1p9miOnR_dUxO5jpIv1hKtsZQuFHAaQpX",
	"scale_bar_detection_model.pt": "11Kfu9xEbjG0Mw2u0zCJlKy_4C6K21qqg",
	"scale_label_recognition_model.pt": "1AND30sQpSrph2CGl86k2aWNqNp-0vLnR",
}

if sys.version_info >= (3, 15):
	MISSING = sentinel("MISSING")
else:
	MISSING = None


async def _download(client: httpx2.AsyncClient, url: str) -> httpx2.Response:
	response = await client.get(url)
	if response.status_code < 400:
		return response

	match response.status_code:
		case 404:
			raise FileNotFoundError(f"{url} [404] - {response.text}")
		case 503:
			raise ConnectionError(
				f"{url} [503] - Something is wrong with the EXSCLAIM servers and checkpoints cannot be downloaded at this time. Please try again later.")
		case _:
			raise ConnectionError(f"{url} [{response.status_code}] - Unknown error from the EXSCLAIM servers.")


async def download_model_checkpoint(file_path: Path, exsclaim_domain: str | MISSING = MISSING):
	"""Downloads a model from the EXSCLAIM servers. The name of the file_path object should match with the name in the server, and the file_path is where it'll be stored."""
	file_path.parent.mkdir(parents=True, exist_ok=True)
	if exsclaim_domain is not MISSING:
		url_attempts = [f"{exsclaim_domain.rstrip('/')}/checkpoints/{file_path.name}"]
	else:
		url_attempts = [
			f"https://exsclaim.materialeyes.org/ftp/{file_path.name}",
			f"https://exsclaim.materialeyes.org/api/checkpoints/{file_path.name}",
			f"https://exsclaim-dev.materialeyes.org/ftp/{file_path.name}",
			f"https://exsclaim-dev.materialeyes.org/api/checkpoints/{file_path.name}",
			None
		]

	async with httpx2.AsyncClient() as client:
		for (url, next_attempt) in itertools.pairwise(url_attempts):
			try:
				response = await _download(client, url)
				break
			except (ConnectionError, FileNotFoundError):
				if next_attempt is None:
					raise
				continue

		with open(file_path, "wb") as file:
			async for bytes_ in response.aiter_bytes(1_024):
				file.write(bytes_)


async def load_model_from_checkpoint(model: torch.nn.Module, model_name: Literal["classifier_model.pt", "object_detection_model.pt",
									 "text_recognition_model.pt", "scale_bar_detection_model.pt", "scale_label_recognition_model.pt"],
									 device) -> torch.nn.Module:
	"""load checkpoint weights into model"""
	checkpoints_path = settings.CHECKPOINTS_PATH
	checkpoint = checkpoints_path / model_name
	model.to(device)

	# download the model if isn't already
	if not checkpoint.is_file():
		checkpoints_path.mkdir(exist_ok=True)
		file_id = model_names_to_googleids[model_name]
		await download_file_from_google_drive(file_id, checkpoint)

	model.load_state_dict(torch.load(checkpoint, map_location=device))

	return model
