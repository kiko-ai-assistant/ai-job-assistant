package user

import (
	"context"
	"errors"

	"ai-job-assistant/backend/internal/app/dto"
	ucerrs "ai-job-assistant/backend/internal/app/errs"
	"ai-job-assistant/backend/internal/app/mapper"
	"ai-job-assistant/backend/internal/domain/port"
	pkgerrs "ai-job-assistant/backend/pkg/errs"

	"github.com/google/uuid"
)

type UpdateUserUC struct {
	user port.UserRepository
}

func NewUpdateUserUC(user port.UserRepository) *UpdateUserUC {
	return &UpdateUserUC{user: user}
}

func (uc *UpdateUserUC) Execute(ctx context.Context, in dto.UpdateUserInput) (*dto.UpdateUserOutput, error) {
	if err := uc.validateInput(&in); err != nil {
		return nil, err
	}

	user, err := uc.user.GetByID(ctx, in.ID)
	if err != nil {
		if errors.Is(err, pkgerrs.ErrObjectNotFound) {
			return nil, ucerrs.ErrUserNotFound
		}
		return nil, ucerrs.Wrap(ucerrs.ErrGetUserDB, err)
	}

	if err := user.UpdateProfile(in.Username, in.FirstName, in.LastName, in.Language); err != nil {
		return nil, ucerrs.Wrap(ucerrs.ErrInvalidInput, err)
	}

	if err := uc.user.Update(ctx, user); err != nil {
		if errors.Is(err, pkgerrs.ErrObjectAlreadyExists) {
			return nil, ucerrs.ErrUsernameAlreadyExists
		}
		return nil, ucerrs.Wrap(ucerrs.ErrUpdateUserDB, err)
	}

	return mapper.ToUpdateUserOutput(user), nil
}

func (uc *UpdateUserUC) validateInput(in *dto.UpdateUserInput) error {
	if in.ID == uuid.Nil {
		return ucerrs.Wrap(
			ucerrs.ErrInvalidInput,
			pkgerrs.WithLocation(pkgerrs.NewValueRequiredError("id"), pkgerrs.LocationPath),
		)
	}
	return nil
}
