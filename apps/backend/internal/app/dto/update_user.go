package dto

import "github.com/google/uuid"

type UpdateUserInput struct {
	ID        uuid.UUID
	Username  *string
	FirstName *string
	LastName  *string
	Language  *string
}

type UpdateUserOutput UserDTO
