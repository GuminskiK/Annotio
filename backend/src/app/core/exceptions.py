from fastapi import HTTPException, status
from src.app.core.config import settings

class AppBaseException(HTTPException):
    """Base class for all app exceptions."""


class ResourceNotFoundException(AppBaseException):
    def __init__(self, resource_name: str = "Resource"):
        super().__init__(status_code=status.HTTP_404_NOT_FOUND, detail=f"{resource_name} not found")

class ForbiddenException(AppBaseException):
    def __init__(self, detail: str = "Not authorized to perform this action"):
        super().__init__(status_code=status.HTTP_403_FORBIDDEN, detail=detail)

class BadRequestException(AppBaseException):
    def __init__(self, detail: str = "Bad Request"):
        super().__init__(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)

class UnauthorizedException(AppBaseException):
    def __init__(self, detail: str = "Unauthorized"):
        super().__init__(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail)

class InternalServerErrorException(AppBaseException):
    def __init__(self, detail: str = "Internal server error"):
        super().__init__(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=detail)

class ConflictException(AppBaseException):
    def __init__(self, detail: str = "Conflict"):
        super().__init__(status_code=status.HTTP_409_CONFLICT, detail=detail)
###########################

class UserNotFoundException(ResourceNotFoundException):
    def __init__(self, resource_name: str = "User"):
        super().__init__(resource_name=resource_name)

class ApiKeyNotFoundException(ResourceNotFoundException):
    def __init__(self, resource_name: str = "Apikey"):
        super().__init__(resource_name=resource_name)

class TransactionNotFoundException(ResourceNotFoundException):
    def __init__(self, resource_name: str = "Transaction"):
        super().__init__(resource_name=resource_name)

class WalletNotFoundException(ResourceNotFoundException):
    def __init__(self, resource_name: str = "Wallet"):
        super().__init__(resource_name=resource_name)

class CampaignNotFoundException(ResourceNotFoundException):
    def __init__(self, resource_name: str = "Campaign"):
        super().__init__(resource_name=resource_name)

class TaskNotFoundException(ResourceNotFoundException):
    def __init__(self, resource_name: str = "Task"):
        super().__init__(resource_name=resource_name)

class TaskAssignmentNotFoundException(ResourceNotFoundException):
    def __init__(self, resource_name: str = "Task Assignment"):
        super().__init__(resource_name=resource_name)

class RankingNotFoundException(ResourceNotFoundException):
    def __init__(self, resource_name: str = "Ranking"):
        super().__init__(resource_name=resource_name)

class ContainerNotFoundException(ResourceNotFoundException):
    def __init__(self, resource_name: str = "Container"):
        super().__init__(resource_name=resource_name)
##########################

class AdminNeededException(ForbiddenException):
    def __init__(self, detail: str = "Not authorized to perform this action"):
        super().__init__(detail="Only admin can perform this action")

class CurrentUserNeededException(ForbiddenException):
    def __init__(self, detail: str = "Not authorized to perform this action"):
        super().__init__(detail="Only admin or owner can perform this action")

class ForbiddenFromManagingThisContainerException(ForbiddenException):
    def __init__(self, detail: str = "Not authorized to perform this action"):
        super().__init__(detail="Only admin or owner can perform this action")        

#########################

class TwoFaAlreadyEnabledException(BadRequestException):
    def __init__(self, detail: str = "Bad Request"):
        super().__init__(detail="2FA is already enabled")

class TwoFaNotInitiatedException(BadRequestException):
    def __init__(self, detail: str = "Bad Request"):
        super().__init__(detail="2FA setup not initiated")

class TwoFaNotEnabledException(BadRequestException):
    def __init__(self, detail: str = "Bad Request"):
        super().__init__(detail="2FA is not enabled")

class TwoFaSecretMissingException(BadRequestException):
    def __init__(self, detail: str = "Bad Request"):
        super().__init__(detail="2FA secret is missing")

class InvalidTokenException(BadRequestException):
    def __init__(self, detail: str = "Bad Request"):
        super().__init__(detail="Invalid token")

class WrongTokenTypeException(BadRequestException):
    def __init__(self, detail: str = "Bad Request"):
        super().__init__(detail="Wrong token type")

class WrongFileTypeException(BadRequestException):
    def __init__(self, detail: str = "Bad Request"):
        super().__init__(detail="Wrong file type")

class NoFileTypeException(BadRequestException):
    def __init__(self, detail: str = "Bad Request"):
        super().__init__(detail="File type is missing")

class NoFileNameException(BadRequestException):
    def __init__(self, detail: str = "Bad Request"):
        super().__init__(detail="File name is missing")

class NoFileException(BadRequestException):
    def __init__(self, detail: str = "Bad Request"):
        super().__init__(detail="No file uploaded")

class TaskAlreadyReservedException(BadRequestException):
    def __init__(self, detail: str = "Bad Request"):
        super().__init__(detail="Task is already reserved")

class CampaignIDRequiredException(BadRequestException):
    def __init__(self, detail: str = "Bad Request"):
        super().__init__(detail="Campaign ID is required for task creation")

class CampaignNotDraft(BadRequestException):
    def __init__(self, detail: str = "Bad Request"):
        super().__init__(detail="You can not perform this action on a campaign that is not in DRAFT status")

class TimeLimitTooShortException(BadRequestException):
    def __init__(self, detail: str = "Bad Request"):
        super().__init__(detail=f"Time limit must be at least {settings.MIN_TASK_TIME_LIMIT_MINUTES} minutes")

class RewardTooLowException(BadRequestException):
    def __init__(self, detail: str = "Bad Request"):
        super().__init__(detail=f"Reward must be at least {settings.MIN_REWARD_AMOUNT}")


class Invalid2FACodeException(UnauthorizedException):
    def __init__(self, detail: str = "Unauthorized"):
        super().__init__(detail="Invalid 2FA code")

class Required2FACodeException(UnauthorizedException):
    def __init__(self, detail: str = "Unauthorized"):
        super().__init__(detail="Required 2FA code")

class InvalidCredentialsException(UnauthorizedException):
    def __init__(self, detail: str = "Unauthorized"):
        super().__init__(detail=detail if detail != "Unauthorized" else "Invalid credentials")

class NoSessionAndNoAPIKey(UnauthorizedException):
    def __init__(self, detail: str = "Unauthorized"):
        super().__init__(detail="No valid session or API keySS")

#####
class FailedToGetContainersStatsException(InternalServerErrorException):
    def __init__(self, detail: str = "Internal server error"):
        super().__init__(detail="Failed to get containers stats")

class FailedToExecuteActionOnContainerException(InternalServerErrorException):
    def __init__(self, detail: str = "Internal server error"):
        super().__init__(detail="Failed to get containers stats")

#####
class UsernameTakenException(ConflictException):
    def __init__(self, detail: str = "Bad Request"):
        super().__init__(detail="Username taken")

class EmailTakenException(ConflictException):
    def __init__(self, detail: str = "Bad Request"):
        super().__init__(detail="Email taken")