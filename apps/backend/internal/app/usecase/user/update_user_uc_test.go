package user

import (
	"context"
	"errors"
	"testing"
	"time"

	"ai-job-assistant/backend/internal/app/dto"
	ucerrs "ai-job-assistant/backend/internal/app/errs"
	"ai-job-assistant/backend/internal/domain/model"
	"ai-job-assistant/backend/internal/domain/port/mocks"
	pkgerrs "ai-job-assistant/backend/pkg/errs"
	pkgutils "ai-job-assistant/backend/pkg/utils"

	"github.com/google/uuid"
	"github.com/stretchr/testify/assert"
	"github.com/stretchr/testify/mock"
)

func TestUpdateUserUC_Execute(t *testing.T) {
	now := time.Now().UTC()
	createdAt := now.Add(-2 * time.Hour)
	updatedAt := now.Add(-1 * time.Hour)
	userID := uuid.New()
	dbErr := errors.New("db error")

	makeExisting := func() *model.User {
		return model.RestoreUser(
			userID,
			123456789,
			pkgutils.VPtr("johndoe"),
			pkgutils.VPtr("John"),
			pkgutils.VPtr("Doe"),
			model.LanguageEnglish,
			nil,
			createdAt,
			updatedAt,
		)
	}

	tests := []struct {
		name        string
		input       dto.UpdateUserInput
		mockSetup   func(m *mocks.MockUserRepository)
		checkOutput func(t *testing.T, out *dto.UpdateUserOutput)
		wantErr     bool
		expectedErr error
	}{
		{
			name: "full update replaces all fields",
			input: dto.UpdateUserInput{
				ID:        userID,
				Username:  pkgutils.VPtr("newjohn"),
				FirstName: pkgutils.VPtr("Johnny"),
				LastName:  pkgutils.VPtr("Smith"),
				Language:  pkgutils.VPtr("RU"),
			},
			mockSetup: func(m *mocks.MockUserRepository) {
				m.EXPECT().GetByID(mock.Anything, userID).Return(makeExisting(), nil).Once()
				m.EXPECT().Update(mock.Anything, mock.MatchedBy(func(u *model.User) bool {
					return u.Username() != nil && *u.Username() == "newjohn" &&
						u.FirstName() != nil && *u.FirstName() == "Johnny" &&
						u.LastName() != nil && *u.LastName() == "Smith" &&
						u.Language() == model.LanguageRussian
				})).Return(nil).Once()
			},
			checkOutput: func(t *testing.T, out *dto.UpdateUserOutput) {
				assert.Equal(t, userID, out.ID)
				assert.Equal(t, pkgutils.VPtr("newjohn"), out.Username)
				assert.Equal(t, pkgutils.VPtr("Johnny"), out.FirstName)
				assert.Equal(t, pkgutils.VPtr("Smith"), out.LastName)
				assert.Equal(t, model.LanguageRussian, out.Language)
			},
		},
		{
			name: "omitted optional fields are cleared and language resets to default",
			input: dto.UpdateUserInput{
				ID:        userID,
				FirstName: pkgutils.VPtr("John"),
			},
			mockSetup: func(m *mocks.MockUserRepository) {
				m.EXPECT().GetByID(mock.Anything, userID).Return(makeExisting(), nil).Once()
				m.EXPECT().Update(mock.Anything, mock.MatchedBy(func(u *model.User) bool {
					return u.Username() == nil &&
						u.FirstName() != nil && *u.FirstName() == "John" &&
						u.LastName() == nil &&
						u.Language() == model.LanguageDefault
				})).Return(nil).Once()
			},
			checkOutput: func(t *testing.T, out *dto.UpdateUserOutput) {
				assert.Equal(t, userID, out.ID)
				assert.Nil(t, out.Username)
				assert.Equal(t, pkgutils.VPtr("John"), out.FirstName)
				assert.Nil(t, out.LastName)
				assert.Equal(t, model.LanguageDefault, out.Language)
			},
		},
		{
			name:        "empty id returns ErrInvalidInput without calling repo",
			input:       dto.UpdateUserInput{ID: uuid.Nil},
			mockSetup:   func(m *mocks.MockUserRepository) {},
			wantErr:     true,
			expectedErr: ucerrs.ErrInvalidInput,
		},
		{
			name:  "user not found returns ErrUserNotFound",
			input: dto.UpdateUserInput{ID: userID, FirstName: pkgutils.VPtr("John")},
			mockSetup: func(m *mocks.MockUserRepository) {
				m.EXPECT().GetByID(mock.Anything, userID).Return(nil, pkgerrs.ErrObjectNotFound).Once()
			},
			wantErr:     true,
			expectedErr: ucerrs.ErrUserNotFound,
		},
		{
			name:  "get by id db error returns ErrGetUserDB",
			input: dto.UpdateUserInput{ID: userID, FirstName: pkgutils.VPtr("John")},
			mockSetup: func(m *mocks.MockUserRepository) {
				m.EXPECT().GetByID(mock.Anything, userID).Return(nil, dbErr).Once()
			},
			wantErr:     true,
			expectedErr: ucerrs.ErrGetUserDB,
		},
		{
			name:  "invalid username returns ErrInvalidInput without calling Update",
			input: dto.UpdateUserInput{ID: userID, Username: pkgutils.VPtr(""), FirstName: pkgutils.VPtr("John")},
			mockSetup: func(m *mocks.MockUserRepository) {
				m.EXPECT().GetByID(mock.Anything, userID).Return(makeExisting(), nil).Once()
			},
			wantErr:     true,
			expectedErr: ucerrs.ErrInvalidInput,
		},
		{
			name:  "invalid language returns ErrInvalidInput without calling Update",
			input: dto.UpdateUserInput{ID: userID, FirstName: pkgutils.VPtr("John"), Language: pkgutils.VPtr("DE")},
			mockSetup: func(m *mocks.MockUserRepository) {
				m.EXPECT().GetByID(mock.Anything, userID).Return(makeExisting(), nil).Once()
			},
			wantErr:     true,
			expectedErr: ucerrs.ErrInvalidInput,
		},
		{
			name:  "username conflict returns ErrUsernameAlreadyExists",
			input: dto.UpdateUserInput{ID: userID, Username: pkgutils.VPtr("taken"), FirstName: pkgutils.VPtr("John")},
			mockSetup: func(m *mocks.MockUserRepository) {
				m.EXPECT().GetByID(mock.Anything, userID).Return(makeExisting(), nil).Once()
				m.EXPECT().Update(mock.Anything, mock.Anything).Return(pkgerrs.ErrObjectAlreadyExists).Once()
			},
			wantErr:     true,
			expectedErr: ucerrs.ErrUsernameAlreadyExists,
		},
		{
			name:  "update db error returns ErrUpdateUserDB",
			input: dto.UpdateUserInput{ID: userID, FirstName: pkgutils.VPtr("Jane")},
			mockSetup: func(m *mocks.MockUserRepository) {
				m.EXPECT().GetByID(mock.Anything, userID).Return(makeExisting(), nil).Once()
				m.EXPECT().Update(mock.Anything, mock.Anything).Return(dbErr).Once()
			},
			wantErr:     true,
			expectedErr: ucerrs.ErrUpdateUserDB,
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			repo := mocks.NewMockUserRepository(t)
			tt.mockSetup(repo)

			uc := NewUpdateUserUC(repo)
			out, err := uc.Execute(context.Background(), tt.input)

			if tt.wantErr {
				assert.Error(t, err)
				assert.Nil(t, out)
				assert.True(t, errors.Is(err, tt.expectedErr))
			} else {
				assert.NoError(t, err)
				assert.NotNil(t, out)
				tt.checkOutput(t, out)
			}
		})
	}
}
