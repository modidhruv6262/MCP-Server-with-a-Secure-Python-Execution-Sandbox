from pathlib import Path
from server.config import workspace_dir

class ValidationError(ValueError):
    pass


def resolve_workspace_path(relative_path: str, must_exist: bool = True) -> Path:
    if not relative_path or not relative_path.strip():
        raise ValidationError("Path must be a non empty relative path")
    
    candidate = Path(relative_path.strip())
    
    if candidate.is_absolute():
        resolved = candidate.resolve()
    else:
        resolved = (workspace_dir / candidate).resolve()
    
    try:
        resolved.relative_to(workspace_dir)
    except ValueError as e:
        raise ValidationError(f"Access denied '{relative_path}' resolves outside the authorized workspace") from e
    
    if must_exist and not resolved.exists():
        raise ValidationError(f"file or directory not found in workspace: {relative_path}")
    
    return resolved